# REQ/ACK Rule

1. `req` must remain asserted until `ack` is observed.
2. `data` must stay stable while `req` is asserted and `ack` is low.
3. After `ack`, `req` may deassert within 1 to 2 cycles.

