/**
 * Copyright (c) 2020 Raspberry Pi (Trading) Ltd.
 *
 * SPDX-License-Identifier: BSD-3-Clause
 */

// #include <stdio.h>
// #include "pico/stdlib.h"

// int main() {
//     stdio_init_all();
//     while (true) {
//         printf("Hello, world!\n");
//         sleep_ms(1000);
//     }
// }

// #include <stdio.h>
// #include "pico/stdlib.h"

// int main() {
//     stdio_init_all();

//     // Give USB serial time to connect after reboot
//     sleep_ms(2000);

//     printf("Pico USB Echo Ready\r\n");
//     printf("Type something. Pico will send it back in uppercase.\r\n");

//     while (true) {
//         int ch = getchar_timeout_us(0);

//         if (ch != PICO_ERROR_TIMEOUT) {
//             // Convert lowercase a-z to uppercase A-Z
//             if (ch >= 'a' && ch <= 'z') {
//                 ch = ch - 'a' + 'A';
//             }

//             // Send the character back to PC
//             putchar(ch);

//             // If Enter key sends carriage return, also send newline
//             if (ch == '\r') {
//                 putchar('\n');
//             }
//         }

//         tight_loop_contents();
//     }
// }

#include <stdio.h>
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"

int main() {
    stdio_init_all();

    // Disable automatic \n <-> \r\n translation.
    // This is required for binary packets.
    stdio_set_translate_crlf(&stdio_usb, false);

    // Wait so Windows has time to reconnect USB serial
    sleep_ms(2000);

    while (true) {
        int ch = getchar_timeout_us(0);

        if (ch != PICO_ERROR_TIMEOUT) {
            // Echo exactly the same byte back
            putchar_raw(ch);
        }

        tight_loop_contents();
    }
}