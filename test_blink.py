# Test de fonctionnement MicroPython sur GLEDOPTO GL-C-016WL-D
# - Afficheur 16x16 WS2812B : 256 LED sur GPIO16 (sortie principale)
# - LED / sortie standby : GPIO2
import time
from machine import Pin
import neopixel

NOMBRE_LED = 256
np = neopixel.NeoPixel(Pin(16), NOMBRE_LED)
led2 = Pin(2, Pin.OUT, value=0)

for cycle in range(5):
    np.fill((32, 0, 0))      # rouge Tamise (32/255) pour menager l'alimentation
    np.write()
    led2.value(1)
    print("cycle", cycle + 1, "ON")
    time.sleep_ms(400)
    np.fill((0, 0, 0))
    np.write()
    led2.value(0)
    print("cycle", cycle + 1, "OFF")
    time.sleep_ms(400)

print("Test termine : afficheur et GPIO2 eteints")
