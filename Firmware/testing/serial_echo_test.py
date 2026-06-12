import serial
import time

PORT = "COM29"
BAUD = 115200
TEST_SIZE = 10000

print(f"Opening {PORT}...")

with serial.Serial(PORT, BAUD, timeout=3) as ser:
    # Give Pico USB serial time to settle
    time.sleep(2)

    # Remove any old startup text like "Pico raw USB echo ready"
    ser.reset_input_buffer()
    ser.reset_output_buffer()

    # Make test data: 10,000 bytes
    tx_data = bytes((i % 256 for i in range(TEST_SIZE)))

    print(f"Sending {len(tx_data)} bytes...")
    ser.write(tx_data)

    rx_data = ser.read(TEST_SIZE)

    print(f"Received {len(rx_data)} bytes.")

    if rx_data == tx_data:
        print("PASS: Pico echoed all bytes correctly.")
    else:
        print("FAIL: Echo data mismatch.")
        print(f"First mismatch check:")
        for i, (tx, rx) in enumerate(zip(tx_data, rx_data)):
            if tx != rx:
                print(f"Index {i}: sent {tx}, received {rx}")
                break