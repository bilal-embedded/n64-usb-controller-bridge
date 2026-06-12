#include "pico/stdlib.h"

#define TEST_PIN 15

int main() {
    gpio_init(TEST_PIN);
    gpio_set_dir(TEST_PIN, GPIO_OUT);

    while (true) {
        gpio_put(TEST_PIN, 1);
        sleep_us(500);

        gpio_put(TEST_PIN, 0);
        sleep_us(500);
    }
}