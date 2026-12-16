# Panorama SE USB protocol

These notes cover only USB 391a:1061 (PanoSE_CV). Field assignments are based on
the [wire schemas](https://github.com/DXVSI/Tryx-Linux-GUI/tree/production/protocol/wire-v1)
and [transport documentation](https://github.com/DXVSI/Tryx-Linux-GUI/blob/production/README.md)
of DXVSI/Tryx-Linux-GUI and on exchanges with firmware 5.10.4. The Python
implementation uses a small protobuf wire codec and no generated vendor bindings.

## Transport

Use one bidirectional printer interface (class 7, subclass 1, protocol 2).
Arm a read before sending a request. Each message starts with ASCII TRYX,
a 32-bit little-endian payload length and a protobuf envelope. Reads may
fragment or coalesce messages. Reject frames larger than 1 MiB.

Field 1 is the header (version, track ID, optional CRC). A response may include
an error in field 2. Match the response body and track ID, skipping independent
notifications. Bootstrap uses version 1 and track zero. Normal queries use
version 1 and nonzero tracks. Transfers share one nonzero track across all
chunks and use request version zero.

| Request | Reply | Purpose |
| --- | --- | --- |
| 100, 102, 101 | 500, 502, 501 | Model, system configuration and session setup |
| 10 | 10 | Periodic ping with an optional pong |
| 103 | 503 | User media catalog |
| 104 | 504 | User configuration |
| 200 | 600 or silence | Write a modified copy of the configuration |
| 201 | Optional | Activate a layout once |
| 400, 401, 402 | 800, 801, 802 | Begin transfer, data (256 KiB chunks), end transfer |

A session starts with the three bootstrap requests and a ping. On this firmware
the configuration write may succeed without a reply. Only a complete write and
a clean response timeout permit proceeding to readback. Never replay the write.
The work configuration uses single media and the base file name. Trigger the
layout once after reading configuration, then ping every second. Repeated layout
commands were associated with a black screen during hardware testing.

## Media

The uploaded file starts with a little-endian 32-bit header length followed by
protobuf metadata and Annex B H.264. The metadata fields are magic 0x4D584844,
description, media type (2 PNG, 3 GIF), version 1, frame rate, width, height and
frame count, in that order. This layout was checked against the header of a GIF
read back from the target. An upload succeeds only after all chunk acknowledgments
and a matching catalog name and size. This does not verify the entire file hash.
