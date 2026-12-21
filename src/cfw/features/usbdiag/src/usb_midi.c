/* usb_midi.c -- minimal USB-MIDI 1.0 descriptors + event packet layer. */
#include "usb_midi.h"

const uint8_t usb_midi_device_desc[18] = {
    0x12, 0x01,             /* bLength, DEVICE */
    0x00, 0x02,             /* bcdUSB 2.00 */
    0x00, 0x00, 0x00,       /* class/subclass/protocol at interface level */
    0x40,                   /* bMaxPacketSize0 = 64 */
    (uint8_t)(USB_MIDI_VID & 0xFF), (uint8_t)(USB_MIDI_VID >> 8),
    (uint8_t)(USB_MIDI_PID & 0xFF), (uint8_t)(USB_MIDI_PID >> 8),
    0x00, 0x01,             /* bcdDevice 1.00 */
    0x01, 0x02, 0x00,       /* iManufacturer=1, iProduct=2, iSerial=0 */
    0x01                    /* bNumConfigurations */
};

const uint8_t usb_midi_qualifier_desc[10] = {
    0x0A, 0x06,             /* DEVICE QUALIFIER */
    0x00, 0x02,             /* bcdUSB 2.00 */
    0x00, 0x00, 0x00,       /* class/subclass/protocol */
    0x40,                   /* bMaxPacketSize0 */
    0x01,                   /* bNumConfigurations */
    0x00
};

/* One AudioControl + one MIDIStreaming interface, one embedded cable pair,
 * bulk OUT EP3 / bulk IN EP4 (wMaxPacketSize patched by usb_midi_build_config). */
const uint8_t usb_midi_config_desc[USB_MIDI_CFG_LEN] = {
    /* Configuration descriptor */
    0x09, 0x02, 0x52, 0x00, 0x02, 0x01, 0x00, 0x80, 0x32,
    /* AudioControl interface */
    0x09, 0x04, 0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 0x00,
    /* Class-specific AC header: 1 streaming interface (interface 1) */
    0x09, 0x24, 0x01, 0x00, 0x01, 0x09, 0x00, 0x01, 0x01,
    /* MIDIStreaming interface */
    0x09, 0x04, 0x01, 0x00, 0x02, 0x01, 0x03, 0x00, 0x00,
    /* Class-specific MS header: total 46 bytes of MS class descriptors */
    0x07, 0x24, 0x01, 0x00, 0x01, 0x2E, 0x00,
    /* MIDI IN jack (embedded), jack ID 1 */
    0x06, 0x24, 0x02, 0x01, 0x01, 0x00,
    /* MIDI OUT jack (embedded), jack ID 2, source = jack 1 */
    0x09, 0x24, 0x03, 0x01, 0x02, 0x01, 0x01, 0x00, 0x00,
    /* Standard bulk OUT endpoint 3 */
    0x07, 0x05, 0x03, 0x02, 0x00, 0x02, 0x00,
    /* CS endpoint: MS general, 1 embedded jack (ID 1) */
    0x05, 0x25, 0x01, 0x01, 0x01,
    /* Standard bulk IN endpoint 4 IN */
    0x07, 0x05, 0x84, 0x02, 0x00, 0x02, 0x00,
    /* CS endpoint: MS general, 1 embedded jack (ID 2) */
    0x05, 0x25, 0x01, 0x01, 0x02
};

#define CFG_OUT_MPS_OFF 62u
#define CFG_IN_MPS_OFF  74u

void usb_midi_build_config(uint8_t *dst, int high_speed)
{
    uint16_t mps = high_speed ? 512u : 64u;
    for (uint16_t i = 0; i < USB_MIDI_CFG_LEN; ++i)
        dst[i] = usb_midi_config_desc[i];
    dst[CFG_OUT_MPS_OFF]     = (uint8_t)(mps & 0xFFu);
    dst[CFG_OUT_MPS_OFF + 1] = (uint8_t)(mps >> 8);
    dst[CFG_IN_MPS_OFF]      = (uint8_t)(mps & 0xFFu);
    dst[CFG_IN_MPS_OFF + 1]  = (uint8_t)(mps >> 8);
}

/* UTF-16LE string descriptors: 0=lang, 1="libre-tr8s", 2="usbdiag 0.6" */
static const uint8_t str_lang[4] = { 0x04, 0x03, 0x09, 0x04 };
static const uint8_t str_manuf[22] = {
    0x16, 0x03,
    'l', 0, 'i', 0, 'b', 0, 'r', 0, 'e', 0, '-', 0,
    't', 0, 'r', 0, '8', 0, 's', 0
};
static const uint8_t str_product[24] = {
    0x18, 0x03,
    'u', 0, 's', 0, 'b', 0, 'd', 0, 'i', 0, 'a', 0, 'g', 0,
    ' ', 0, '0', 0, '.', 0, '6', 0
};

int usb_midi_get_descriptor(uint8_t dtype, uint8_t index,
                            const uint8_t **buf, uint16_t *len)
{
    if (dtype == 0x01 && index == 0) {              /* DEVICE */
        *buf = usb_midi_device_desc;
        *len = sizeof usb_midi_device_desc;
        return 0;
    }
    if (dtype == 0x02 && index == 0) {              /* CONFIGURATION */
        *buf = usb_midi_config_desc;
        *len = sizeof usb_midi_config_desc;
        return 0;
    }
    if (dtype == 0x03) {                            /* STRING */
        if (index == 0) { *buf = str_lang; *len = sizeof str_lang; return 0; }
        if (index == 1) { *buf = str_manuf; *len = sizeof str_manuf; return 0; }
        if (index == 2) { *buf = str_product; *len = sizeof str_product; return 0; }
    }
    if (dtype == 0x06 && index == 0) {              /* DEVICE QUALIFIER */
        *buf = usb_midi_qualifier_desc;
        *len = sizeof usb_midi_qualifier_desc;
        return 0;
    }
    return -1;
}

uint16_t usb_midi_packetize(const uint8_t *src, uint16_t len, uint8_t *dst)
{
    uint16_t out = 0;
    uint16_t pos = 0;
    while (pos < len) {
        uint16_t rem = (uint16_t)(len - pos);
        uint16_t n = rem >= 3u ? 3u : rem;
        uint8_t cin;
        if (rem > 3u)
            cin = 0x4;                                  /* SysEx body/continue */
        else
            cin = (uint8_t)(n == 3u ? 0x7 : (n == 2u ? 0x6 : 0x5));
        dst[out++] = cin;                               /* cable 0 */
        dst[out++] = n >= 1u ? src[pos] : 0u;
        dst[out++] = n >= 2u ? src[pos + 1u] : 0u;
        dst[out++] = n >= 3u ? src[pos + 2u] : 0u;
        pos = (uint16_t)(pos + n);
    }
    return out;
}

void usb_midi_rx_init(usb_midi_rx_t *rx)
{
    rx->len = 0;
}

int usb_midi_rx_feed(usb_midi_rx_t *rx, const uint8_t pkt[4])
{
    uint8_t cin = (uint8_t)(pkt[0] & 0x0Fu);
    uint16_t n;
    switch (cin) {
    case 0x4: n = 3; break;
    case 0x5: n = 1; break;
    case 0x6: n = 2; break;
    case 0x7: n = 3; break;
    default: return 0;                                  /* ignore non-SysEx */
    }
    if ((uint32_t)rx->len + n > USB_MIDI_RX_CAP)
        return -1;
    for (uint16_t i = 0; i < n; ++i)
        rx->buf[rx->len++] = pkt[1u + i];
    if (rx->len >= 2u && rx->buf[rx->len - 1u] == 0xF7u) {
        if (rx->buf[0] != 0xF0u) {
            rx->len = 0;
            return -1;
        }
        return 1;
    }
    return 0;
}
