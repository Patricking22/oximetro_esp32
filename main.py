 --- IMPORTS ---
from machine import Pin, SoftI2C
from time import sleep_ms, ticks_us, ticks_diff, ticks_ms
from utime import ticks_diff, ticks_us # Keep both for compatibility
import ssd1306
from max30102 import MAX30102 # Using your provided library

# --- CONSTANTES ---
MAX_HISTORY = 32
FINGER_THRESHOLD = 5000
IR_BRIGHTNESS = 0x68
RED_BRIGHTNESS = 0x35

# --- PINES Y HARDWARE ---
I2C_SDA_PIN = 21
I2C_SCL_PIN = 22
i2c = SoftI2C(sda=Pin(I2C_SDA_PIN), scl=Pin(I2C_SCL_PIN), freq=400000)

# --- INICIALIZACIÓN DE LA PANTALLA OLED ---
try:
    display = ssd1306.SSD1306_I2C(128, 64, i2c)
    display.fill(0); display.text("Iniciando...", 0, 0); display.show()
except Exception as e:
    print(f"Error iniciando OLED: {e}")
    while True: sleep_ms(1000)

# --- VARIABLES GLOBALES ---
ir_history = []; red_history = []; beats_history = []
beat = False # Flag for heart animation
beats = 0.0; spo2 = 0.0; finger_present = False
last_temp = 0.0; last_temp_read_time = 0; t_start = ticks_us()

# --- INICIALIZACIÓN DEL SENSOR ---
try:
    sensor = MAX30102(i2c=i2c)
    if not sensor.check_part_id():
        print("Sensor MAX30102 no encontrado.")
        display.fill(0); display.text("Sensor ERROR", 0, 10); display.show()
        while True: sleep_ms(1000)
    else:
        print("Sensor MAX30102 conectado y reconocido.")
except Exception as e:
    print(f"Error inicializando sensor MAX30102: {e}")
    display.fill(0); display.text("Sensor INIT ERR", 0, 10); display.show()
    while True: sleep_ms(1000)

# --- CONFIGURACIÓN DEL SENSOR ---
print("Configurando sensor para BPM y SpO2...")
try:
    sensor.setup_sensor(led_mode=2, sample_rate=100, sample_avg=1,
                        pulse_width=411, adc_range=16384)
    sensor.set_pulse_amplitude_red(IR_BRIGHTNESS) # IR LED
    sensor.set_pulse_amplitude_it(RED_BRIGHTNESS) # Red LED
    print(f"Sensor configurado. IR={hex(IR_BRIGHTNESS)}, Red={hex(RED_BRIGHTNESS)}, Umbral={FINGER_THRESHOLD}\n")
    sleep_ms(1000)
except Exception as e:
    print(f"Error configurando sensor: {e}")
    display.fill(0); display.text("Sensor CFG ERR", 0, 10); display.show()
    while True: sleep_ms(1000)

# --- FUNCIÓN DE DIBUJO DEL CORAZÓN ---
def draw_small_heart(x, y):
    display.pixel(x+1, y, 1); display.pixel(x+2, y, 1); display.pixel(x+4, y, 1); display.pixel(x+5, y, 1)
    display.pixel(x, y+1, 1); display.pixel(x+6, y+1, 1)
    display.pixel(x, y+2, 1); display.pixel(x+6, y+2, 1)
    display.pixel(x+1, y+3, 1); display.pixel(x+5, y+3, 1)
    display.pixel(x+2, y+4, 1); display.pixel(x+4, y+4, 1)
    display.pixel(x+3, y+5, 1)

# --- BUCLE PRINCIPAL ---
print("Iniciando bucle principal...")
while True:
    try:
        samples_read_in_loop = 0

        # --- Read samples ---
        sensor.check()
        while sensor.available():
            current_ir = sensor.pop_red_from_storage() # IR is read via 'pop_red'
            current_red = sensor.pop_ir_from_storage() # Red is read via 'pop_ir'
            samples_read_in_loop += 1

            # --- Process if finger detected ---
            if current_ir > FINGER_THRESHOLD:
                if not finger_present: # First detection
                    print(f"Dedo detectado. Valor IR inicial: {current_ir:.0f}")
                    finger_present = True
                    ir_history = []; red_history = []; beats_history = []
                    t_start = ticks_us()

                ir_history.append(current_ir); ir_history = ir_history[-MAX_HISTORY:]
                red_history.append(current_red); red_history = red_history[-MAX_HISTORY:]

                # --- BPM Peak Detection ---
                if len(ir_history) > 10:
                    ir_min, ir_max = min(ir_history), max(ir_history)
                    if ir_max - ir_min > 50:
                        threshold_on = (ir_min + ir_max * 3) // 4
                        threshold_off = (ir_min + ir_max) // 2

                        if not beat and current_ir > threshold_on:
                            beat = True # Pulse rising edge
                            t_us = ticks_diff(ticks_us(), t_start)
                            if t_us > 100000:
                                t_s = t_us / 1000000.0
                                bpm = (1.0 / t_s) * 60.0
                                t_start = ticks_us()

                                if 40.0 < bpm < 200.0:
                                    beats_history.append(bpm)
                                    beats_history = beats_history[-MAX_HISTORY:]
                                    beats = round(sum(beats_history) / len(beats_history), 1)

                                    # --- SpO2 Calculation ---
                                    if len(red_history) > 10:
                                        red_min, red_max = min(red_history), max(red_history)
                                        ac_ir = ir_max - ir_min; dc_ir = sum(ir_history)/len(ir_history)
                                        ac_red = red_max - red_min; dc_red = sum(red_history)/len(red_history)
                                        if dc_ir > 0 and dc_red > 0 and ac_ir > 0 and ac_red > 0:
                                            R = (ac_red / dc_red) / (ac_ir / dc_ir)
                                            if 0.4 < R < 1.2:
                                                spo2_calc = 110.0 - (25.0 * R)
                                                spo2 = max(80.0, min(100.0, spo2_calc))
                                            else: spo2 = 0
                                        else: spo2 = 0
                                    else: spo2 = 0
                                else: spo2 = 0 # BPM unrealistic

                        if beat and current_ir < threshold_off:
                            beat = False # Pulse falling edge

            else: # Finger likely removed
                 if finger_present:
                    print(f"Dedo retirado. Valor IR: {current_ir:.0f}")
                    finger_present = False; beat = False # Stop heart animation
                    beats = 0.0; spo2 = 0.0; last_temp = 0.0
                    beats_history = []; ir_history = []; red_history = []


        # --- READ TEMPERATURE ---
        current_time = ticks_ms()
        if finger_present and ticks_diff(current_time, last_temp_read_time) > 5000: # Every 5s
             try:
                 last_temp = sensor.read_temperature()
                 print(f"Temperatura: {last_temp:.1f} C")
                 last_temp_read_time = current_time
             except Exception as e:
                 print(f"Error leyendo temperatura: {e}")

        # --- UPDATE OLED DISPLAY ---
        display.fill(0)
        display.text("GDTEI", 128 - 40, 0, 1)

        # Format display strings
        bpm_text = str(int(beats)) if finger_present else "---"
        spo2_text = f"{spo2:.1f}" if finger_present and spo2 > 0 else "---" # Decimal SpO2
        temp_text = f"{last_temp:.1f}" if finger_present else "--.-"       # Decimal Temp

        # --- NUEVO LAYOUT VERTICAL ---
        y_bpm = 15
        y_spo2 = 30
        y_temp = 45
        x_label = 5
        x_value = 55
        x_heart = 40 # Slightly left of value

        # Dibuja Etiquetas (tamaño 1)
        display.text("BPM:", x_label, y_bpm + 4, 1)  # Adjusted Y for size 2 alignment
        display.text("OXI:", x_label, y_spo2 + 4, 1)
        display.text("TEMP:", x_label, y_temp + 4, 1)

        # Dibuja Valores (tamaño 2)
        display.text(bpm_text, x_value, y_bpm, 2)
        display.text(spo2_text, x_value, y_spo2, 2)
        display.text(temp_text, x_value, y_temp, 2)
        
        # --- CORRECCIÓN POSICIÓN 'C' ---
        # Calculate position AFTER the temp value text
        # Size 2 font is 16px wide per char
        temp_value_width = len(temp_text) * 16
        c_pos_x = x_value + temp_value_width + 2 # Add small gap
        # Ensure 'C' doesn't go off screen
        if c_pos_x < 120: 
             display.text("C", c_pos_x, y_temp + 4, 1) # Size 1, aligned vertically

        # Dibuja corazón parpadeante (solo el contorno cuando beat=True)
        if beat:
            draw_small_heart(x_heart, y_bpm + 1)

        display.show()

        if samples_read_in_loop == 0: sleep_ms(20)

    except Exception as e:
        print(f"Error fatal en el bucle principal: {e}")
        sleep_ms(2000)
        # import machine; machine.soft_reset() # Consider uncommenting