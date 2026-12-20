/*
 * acc-scope: capture the FTDX10's spectrum scope stream from its ACC jack
 * and forward it to 5trig over USB serial.
 *
 * The radio is the SPI master on the ACC jack. It only streams while
 * something answers its once-a-second "alive\0" heartbeat on the CNT serial
 * line, so this firmware echoes every CNT byte straight back (the same thing
 * a TX->RX loopback does) and captures SPI frames with DMA, using the rising
 * edge of CS to mark the end of each frame.
 *
 * Wiring, safety notes and the USB packet format are in ../README.md.
 */

#include <string.h>

#include "pico/stdlib.h"
#include "pico/bootrom.h"
#include "hardware/dma.h"
#include "hardware/gpio.h"
#include "hardware/irq.h"
#include "hardware/spi.h"
#include "hardware/sync.h"
#include "hardware/uart.h"
#include "tusb.h"

// --- Pins -----------------------------------------------------------------

#define PIN_CNT_TX   0    // UART0 TX  -> ACC CNT RX (via 1k resistor)
#define PIN_CNT_RX   1    // UART0 RX  <- ACC CNT TX
#define PIN_SPI_RX   16   // SPI0 RX   <- ACC scope data
#define PIN_SPI_CS   17   // SPI0 CSn  <- ACC chip select
#define PIN_SPI_SCK  18   // SPI0 SCK  <- ACC clock

#define CNT_UART     uart0
#define CNT_BAUD     115200
#define SCOPE_SPI    spi0

// --- Capture buffers --------------------------------------------------------

// Frames are expected to be 4096 bytes; the extra room lets the host see
// (and report) anything longer instead of silently truncating it.
#define FRAME_MAX    8192
#define NUM_BUFS     4

// Single-producer (CS interrupt) / single-consumer (main loop) ring.
// The interrupt fills frame_buf[head]; the main loop sends frame_buf[tail].
static uint8_t frame_buf[NUM_BUFS][FRAME_MAX];
static volatile uint16_t frame_len[NUM_BUFS];
static volatile uint32_t head, tail;

static int dma_ch;
static dma_channel_config dma_cfg;

// --- Statistics (reported to the host once a second) -----------------------

static volatile uint32_t frames_captured;
static volatile uint32_t frames_dropped;    // ring full: host not keeping up
static volatile uint32_t frames_overlong;   // longer than FRAME_MAX
static volatile uint16_t len_min = 0xFFFF;
static volatile uint16_t len_max;
static volatile uint32_t heartbeats;
static volatile uint32_t cnt_bytes;
static volatile bool echo_enabled = true;

// --- CNT bytes from the radio, forwarded to the host for inspection --------

#define CNT_LOG_SIZE 512
static volatile uint8_t cnt_log[CNT_LOG_SIZE];
static volatile uint32_t cnt_log_head, cnt_log_tail;

// --- SPI capture -------------------------------------------------------------

static void dma_start(uint8_t *dst) {
    dma_channel_configure(dma_ch, &dma_cfg, dst, &spi_get_hw(SCOPE_SPI)->dr,
                          FRAME_MAX, true);
}

// CS went high: the radio has finished clocking out a frame.
static void on_cs_rise(void) {
    // No bytes arrive while CS is high; give the DMA a moment to drain
    // whatever is still sitting in the SPI RX FIFO.
    for (int i = 0; i < 200 && spi_is_readable(SCOPE_SPI) && dma_channel_is_busy(dma_ch); i++)
        tight_loop_contents();

    uint32_t remaining = dma_channel_hw_addr(dma_ch)->transfer_count & 0x0FFFFFFF;
    uint32_t got = FRAME_MAX - remaining;
    dma_channel_abort(dma_ch);

    // Bytes left in the FIFO mean the DMA stopped at FRAME_MAX.
    bool overlong = false;
    while (spi_is_readable(SCOPE_SPI)) {
        (void)spi_get_hw(SCOPE_SPI)->dr;
        overlong = true;
    }
    if (overlong)
        frames_overlong++;

    if (got == 0) {  // stray edge
        dma_start(frame_buf[head]);
        return;
    }

    if (got < len_min) len_min = got;
    if (got > len_max) len_max = got;

    uint32_t next = (head + 1) % NUM_BUFS;
    if (next == tail) {
        // The main loop still owns every other buffer; reuse this one.
        frames_dropped++;
        dma_start(frame_buf[head]);
        return;
    }
    frame_len[head] = got;
    __dmb();
    head = next;
    frames_captured++;
    dma_start(frame_buf[head]);
}

static void gpio_cb(uint gpio, uint32_t events) {
    if (gpio == PIN_SPI_CS && (events & GPIO_IRQ_EDGE_RISE))
        on_cs_rise();
}

static void scope_init(void) {
    spi_init(SCOPE_SPI, 2000000);  // baud is ignored in slave mode
    spi_set_format(SCOPE_SPI, 8, SPI_CPOL_0, SPI_CPHA_1, SPI_MSB_FIRST);
    spi_set_slave(SCOPE_SPI, true);
    // SPI0 TX (GP19) is deliberately left unassigned: we never drive MISO.
    gpio_set_function(PIN_SPI_RX, GPIO_FUNC_SPI);
    gpio_set_function(PIN_SPI_CS, GPIO_FUNC_SPI);
    gpio_set_function(PIN_SPI_SCK, GPIO_FUNC_SPI);
    gpio_pull_up(PIN_SPI_CS);  // an unplugged cable must not look like a frame

    dma_ch = dma_claim_unused_channel(true);
    dma_cfg = dma_channel_get_default_config(dma_ch);
    channel_config_set_transfer_data_size(&dma_cfg, DMA_SIZE_8);
    channel_config_set_read_increment(&dma_cfg, false);
    channel_config_set_write_increment(&dma_cfg, true);
    channel_config_set_dreq(&dma_cfg, spi_get_dreq(SCOPE_SPI, false));
    dma_start(frame_buf[head]);

    gpio_set_irq_enabled_with_callback(PIN_SPI_CS, GPIO_IRQ_EDGE_RISE, true, gpio_cb);
}

// --- CNT heartbeat ----------------------------------------------------------

static const uint8_t ALIVE_PKT[] = {'a', 'l', 'i', 'v', 'e', 0};

static void on_cnt_rx(void) {
    static uint32_t alive_pos;

    while (uart_is_readable(CNT_UART)) {
        uint8_t b = uart_getc(CNT_UART);
        // Echo first: the radio wants its heartbeat back within 10 ms.
        if (echo_enabled)
            uart_putc_raw(CNT_UART, b);

        cnt_bytes++;
        if (b == ALIVE_PKT[alive_pos]) {
            if (++alive_pos == sizeof ALIVE_PKT) {
                heartbeats++;
                alive_pos = 0;
            }
        } else {
            alive_pos = (b == ALIVE_PKT[0]) ? 1 : 0;
        }

        uint32_t next = (cnt_log_head + 1) % CNT_LOG_SIZE;
        if (next != cnt_log_tail) {
            cnt_log[cnt_log_head] = b;
            cnt_log_head = next;
        }
    }
}

static void cnt_init(void) {
    uart_init(CNT_UART, CNT_BAUD);
    uart_set_format(CNT_UART, 8, 1, UART_PARITY_NONE);
    uart_set_hw_flow(CNT_UART, false, false);
    uart_set_fifo_enabled(CNT_UART, true);
    gpio_set_function(PIN_CNT_TX, GPIO_FUNC_UART);
    gpio_set_function(PIN_CNT_RX, GPIO_FUNC_UART);
    gpio_pull_up(PIN_CNT_RX);

    irq_set_exclusive_handler(UART0_IRQ, on_cnt_rx);
    irq_set_enabled(UART0_IRQ, true);
    uart_set_irq_enables(CNT_UART, true, false);
}

// --- USB packets --------------------------------------------------------------
//
// Every packet: A5 5A | type u8 | flags u8 | seq u16 LE | len u16 LE | payload

#define PKT_FRAME   0x01  // raw SPI frame exactly as received (not inverted)
#define PKT_STATUS  0x02  // struct status_payload
#define PKT_CNT     0x03  // raw bytes the radio sent on the CNT line

#define FLAG_ECHO   0x01  // heartbeat echo is enabled

#define HDR_LEN     8

struct __attribute__((packed)) status_payload {
    uint32_t uptime_ms;
    uint32_t frames_captured;
    uint32_t frames_dropped;
    uint32_t frames_overlong;
    uint32_t heartbeats;
    uint32_t cnt_bytes;
    uint16_t len_min;
    uint16_t len_max;
};

static uint16_t tx_seq;
static bool tx_busy;
static uint8_t tx_hdr[HDR_LEN];
static uint32_t tx_hdr_sent;
static const uint8_t *tx_payload;
static uint32_t tx_payload_len, tx_payload_sent;
static bool tx_is_frame;  // release the ring slot when done

static struct status_payload status_buf;
static uint8_t cnt_buf[CNT_LOG_SIZE];

static void tx_begin(uint8_t type, const uint8_t *payload, uint32_t len, bool is_frame) {
    tx_hdr[0] = 0xA5;
    tx_hdr[1] = 0x5A;
    tx_hdr[2] = type;
    tx_hdr[3] = echo_enabled ? FLAG_ECHO : 0;
    tx_hdr[4] = tx_seq & 0xFF;
    tx_hdr[5] = tx_seq >> 8;
    tx_hdr[6] = len & 0xFF;
    tx_hdr[7] = len >> 8;
    tx_seq++;
    tx_hdr_sent = 0;
    tx_payload = payload;
    tx_payload_len = len;
    tx_payload_sent = 0;
    tx_is_frame = is_frame;
    tx_busy = true;
}

static void tx_finish(void) {
    if (tx_is_frame) {
        __dmb();
        tail = (tail + 1) % NUM_BUFS;
    }
    tx_busy = false;
}

// Push as much of the current packet as the CDC FIFO will take, never blocking.
static void tx_pump(void) {
    while (tx_busy) {
        uint32_t room = tud_cdc_write_available();
        if (room == 0)
            break;
        if (tx_hdr_sent < HDR_LEN) {
            tx_hdr_sent += tud_cdc_write(tx_hdr + tx_hdr_sent, MIN(room, HDR_LEN - tx_hdr_sent));
        } else if (tx_payload_sent < tx_payload_len) {
            tx_payload_sent += tud_cdc_write(tx_payload + tx_payload_sent,
                                             MIN(room, tx_payload_len - tx_payload_sent));
        } else {
            tx_finish();
        }
    }
    if (tx_busy && tx_hdr_sent == HDR_LEN && tx_payload_sent == tx_payload_len)
        tx_finish();
    tud_cdc_write_flush();
}

static uint32_t cnt_log_take(uint8_t *dst) {
    uint32_t n = 0;
    while (cnt_log_tail != cnt_log_head) {
        dst[n++] = cnt_log[cnt_log_tail];
        cnt_log_tail = (cnt_log_tail + 1) % CNT_LOG_SIZE;
    }
    return n;
}

static void fill_status(void) {
    status_buf.uptime_ms = to_ms_since_boot(get_absolute_time());
    status_buf.frames_captured = frames_captured;
    status_buf.frames_dropped = frames_dropped;
    status_buf.frames_overlong = frames_overlong;
    status_buf.heartbeats = heartbeats;
    status_buf.cnt_bytes = cnt_bytes;
    status_buf.len_min = len_min == 0xFFFF ? 0 : len_min;
    status_buf.len_max = len_max;
}

// Single-byte commands from the host.
static void handle_host_input(void) {
    while (tud_cdc_available()) {
        int c = tud_cdc_read_char();
        if (c == 'E')
            echo_enabled = true;
        else if (c == 'e')
            echo_enabled = false;
    }
}

// Opening the port at 1200 baud reboots into the USB bootloader, so new
// firmware can be loaded without pressing BOOTSEL.
void tud_cdc_line_coding_cb(uint8_t itf, cdc_line_coding_t const *coding) {
    (void)itf;
    if (coding->bit_rate == 1200)
        reset_usb_boot(0, 0);
}

int main(void) {
#ifdef PICO_DEFAULT_LED_PIN
    gpio_init(PICO_DEFAULT_LED_PIN);
    gpio_set_dir(PICO_DEFAULT_LED_PIN, GPIO_OUT);
#endif
    tusb_init();
    cnt_init();
    scope_init();

    absolute_time_t next_status = make_timeout_time_ms(1000);
    absolute_time_t next_cnt = make_timeout_time_ms(50);
    uint32_t led_frames = 0;

    for (;;) {
        tud_task();

        if (!tud_cdc_connected()) {
            // Nobody listening: discard queued frames rather than send stale ones.
            if (tx_busy) {
                tud_cdc_write_clear();
                tx_finish();
            }
            while (tail != head)
                tail = (tail + 1) % NUM_BUFS;
            continue;
        }

        handle_host_input();
        tx_pump();
        if (tx_busy)
            continue;

        if (time_reached(next_status)) {
            next_status = make_timeout_time_ms(1000);
            fill_status();
            tx_begin(PKT_STATUS, (const uint8_t *)&status_buf, sizeof status_buf, false);
        } else if (cnt_log_head != cnt_log_tail && time_reached(next_cnt)) {
            next_cnt = make_timeout_time_ms(50);
            uint32_t n = cnt_log_take(cnt_buf);
            tx_begin(PKT_CNT, cnt_buf, n, false);
        } else if (tail != head) {
            __dmb();
            tx_begin(PKT_FRAME, frame_buf[tail], frame_len[tail], true);
        }

#ifdef PICO_DEFAULT_LED_PIN
        // Blink roughly every 15 frames so a live stream is visible at a glance.
        if (frames_captured / 15 != led_frames) {
            led_frames = frames_captured / 15;
            gpio_xor_mask(1u << PICO_DEFAULT_LED_PIN);
        }
#endif
    }
}
