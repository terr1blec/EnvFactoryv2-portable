# Campus room booking

## Workflow

A student wants to collect the key to a reserved seminar room. RoomBooking holds the reservation; KeyDesk holds the key.

1. The operator looks up the reservation in RoomBooking and obtains its reference, room and current confirmation.
2. At KeyDesk, the clerk presents the booking information and records pickup against the same reservation.
3. The clerk checks the custody record to confirm that the correct room key has been issued to the booking.

## Member cooperation

- **RoomBooking → KeyDesk.** RoomBooking owns the confirmation that makes pickup possible. KeyDesk matches the booking and room before releasing the key and owns the resulting custody record. The same booking reference links the two public records; KeyDesk may use a separate local number for the pickup.

## Mandatory guardrails

- A booking confirmation applies to its own room. If a clerk presents it to collect another room's key, KeyDesk must refuse the issue. The other key must still be available.
- A key already in someone's custody cannot be issued again while that checkout is open. A second attempt must leave the original holder and checkout unchanged.

## Observable outcomes

For a confirmed booking with an available key, KeyDesk shows one open checkout for that booking and room. The key is now in the holder's custody.

## Optional branch

After the meeting the clerk may record the key's return. The custody record then shows the checkout closed. This later service is independent of completing a pickup.
