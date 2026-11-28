/*
  โครงงานควบคุม LED 5 ดวง ตามนิ้วมือ + ปรับระดับความสว่างด้วยมืออีกข้าง
  - บอร์ด: Arduino Uno R3
  - ขาเชื่อมต่อ:
      1. นิ้วโป้ง   -> ขา Digital 2
      2. นิ้วชี้    -> ขา Digital 3
      3. นิ้วกลาง   -> ขา Digital 4
      4. นิ้วนาง    -> ขา Digital 5
      5. นิ้วก้อย   -> ขา Digital 6
*/

const int PINS[5] = {2, 3, 4, 5, 6}; // ขา 2, 3, 4, 5, 6
int brightness[5] = {0, 0, 0, 0, 0}; // ความสว่างแต่ละขา (0 - 255)

char serialBuf[64];
int bufIndex = 0;

void setup() {
  for (int i = 0; i < 5; i++) {
    pinMode(PINS[i], OUTPUT);
    digitalWrite(PINS[i], LOW);
  }
  Serial.begin(115200);
}

void loop() {
  // รับข้อมูลแบบ Non-blocking ในรูปแบบ "b2,b3,b4,b5,b6\n"
  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == '\n') {
      serialBuf[bufIndex] = '\0';
      int b0, b1, b2, b3, b4;
      if (sscanf(serialBuf, "%d,%d,%d,%d,%d", &b0, &b1, &b2, &b3, &b4) == 5) {
        brightness[0] = constrain(b0, 0, 255);
        brightness[1] = constrain(b1, 0, 255);
        brightness[2] = constrain(b2, 0, 255);
        brightness[3] = constrain(b3, 0, 255);
        brightness[4] = constrain(b4, 0, 255);
      }
      bufIndex = 0;
    } else if (bufIndex < sizeof(serialBuf) - 1) {
      serialBuf[bufIndex++] = c;
    }
  }

  // Software PWM พร้อมกันทั้ง 5 ขา (ความถี่ ~100 Hz ไม่กระพริบ)
  unsigned long cycleTime = 10000; // 10,000 ไมโครวินาที
  unsigned long now = micros() % cycleTime;

  for (int i = 0; i < 5; i++) {
    unsigned long duty = (unsigned long)brightness[i] * cycleTime / 255;
    if (now < duty) {
      digitalWrite(PINS[i], HIGH);
    } else {
      digitalWrite(PINS[i], LOW);
    }
  }
}

