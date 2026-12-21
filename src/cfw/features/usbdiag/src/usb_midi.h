/* usb_midi.h -- minimal class-compliant USB-MIDI 1.0 device descriptors and
 * USB-MIDI event packetisation/reassembly for the standalone usbdiag image.
 *
 * Own descriptors written from the public USB MIDI 1.0 class specification.
 * Endpoints are EP 0x03 OUT / 0x84 IN, matching the BMC endpoint-slot table
 * (EP3 -> slot 2, EP4 -> slot 4). VID/PID are placeholders.
 */
#ifndef USBDIAG_USB_MIDI_H
#define USBDIAG_USB_MIDI_H

#include <stdint.h>

#define USB_MIDI_VID 0x1209u
#define USB_MIDI_PID 0x0001u
#define USB_MIDI_CFG_LEN 82u

extern const uint8_t usb_midi_device_desc[18];
extern const uint8_t usb_midi_config_desc[USB_MIDI_CFG_LEN];
extern const uint8_t usb_midi_qualifier_desc[10];

/* Build a mutable config descriptor with bulk endpoint wMaxPacketSize patched
 * for the negotiated speed (512 high-speed, 64 full-speed). */
void usb_midi_build_config(uint8_t *dst, int high_speed);

/* Standard GET_DESCRIPTOR lookup. Returns 0 on success and points *buf and *len
 * at a static descriptor, or -1 for an unsupported type/index. */
int usb_midi_get_descriptor(uint8_t dtype, uint8_t index,
                            const uint8_t **buf, uint16_t *len);

/* Packetize raw MIDI/SysEx bytes (F0..F7) into 4-byte USB-MIDI event packets
 * (cable 0; CIN 4 body, CIN 5/6/7 final 1/2/3 bytes). Returns bytes written
 * (always a multiple of 4). Caller provides at least 4*ceil(len/3) bytes. */
uint16_t usb_midi_packetize(const uint8_t *src, uint16_t len, uint8_t *dst);

/* Reassemble inbound USB-MIDI event packets (cable 0) into one SysEx frame. */
#define USB_MIDI_RX_CAP 256u
typedef struct {
    uint8_t buf[USB_MIDI_RX_CAP];
    uint16_t len;
} usb_midi_rx_t;

void usb_midi_rx_init(usb_midi_rx_t *rx);
/* Feed one 4-byte event packet. Returns 1 when rx->buf holds a complete
 * F0..F7 frame, 0 while incomplete, -1 on overflow/malformed frame. */
int usb_midi_rx_feed(usb_midi_rx_t *rx, const uint8_t pkt[4]);

#endif
