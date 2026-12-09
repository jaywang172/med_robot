/*
 * 智慧送藥車底盤韌體：Arduino Uno + L298N + 2x 520 12V 偏軸直流減速馬達
 *
 * 功能：
 *   1. 兩輪差速 PWM 控制（相容有/無編碼器版本，調整 HAS_ENCODERS 即可）
 *   2. 內建 500ms 通訊逾時自動剎車（Watchdog），Jetson 當機或 USB 鬆脫時立即停機
 *   3. 支援硬體外部中斷讀取雙輪 AB 相編碼器（D2/D4 左輪、D3/D5 右輪）
 *   4. 預留 A0~A3 四個藥格電磁鎖／繼電器觸發腳位（脈衝 500ms）
 *
 * 序列埠協定（115200 baud，換行結尾 '\n'）：
 *   V <left_pwm> <right_pwm>   設定左右輪 PWM (-255 ~ 255)
 *   STOP                       立即急停（主動短接剎車）
 *   ENC                        回報累計編碼器脈衝：ENC <left_ticks> <right_ticks>
 *   RSTENC                     歸零編碼器計數
 *   BOX <1-4>                  觸發對應藥格解鎖（500ms 脈衝）
 *   PING                       回傳 PONG
 */

// 預設 0 = 2 線無編碼器 520 馬達（由 YDLIDAR-X2L 搭配 rf2o_laser_odometry 算里程計）
// 若日後換成 6 線編碼器馬達，改為 1 即可啟用 D2/D4、D3/D5 硬體中斷計數
#define HAS_ENCODERS 0

// 選配 MPU6050 IMU（I2C: A4=SDA, A5=SCL），裝上後改為 1 即可用 IMU 指令回傳 6 軸數據補轉彎角速度
#define HAS_MPU6050 0

// 實體紅色急停按鈕（D9 接開關至 GND，使用內部上拉；按下拉低即立刻硬體剎車並鎖定）
#define HAS_HW_ESTOP 1
const int PIN_HW_ESTOP = 9;

#if HAS_MPU6050
#include <Wire.h>
const uint8_t MPU_ADDR = 0x68;
#endif

// === L298N 腳位定義（避開 D0/D1 Serial 與 D2/D3 外部中斷）===
// 左輪 (Channel A)
const int PIN_ENA = 6;   // PWM
const int PIN_IN1 = 7;
const int PIN_IN2 = 8;

// 右輪 (Channel B)
const int PIN_ENB = 11;  // PWM
const int PIN_IN3 = 12;
const int PIN_IN4 = 13;

// 若馬達實際轉向相反，將對應項目改為 true
const bool INVERT_LEFT_MOTOR  = false;
const bool INVERT_RIGHT_MOTOR = false;

// 無編碼器兩輪直線微調係數（0.70 ~ 1.20）
// 若送出 V 120 120 時車子往右偏，代表左輪較快 -> 把 LEFT_MOTOR_TRIM 調小（如 0.92）
const float LEFT_MOTOR_TRIM  = 1.00;
const float RIGHT_MOTOR_TRIM = 1.00;

// === 編碼器腳位（Uno 僅 D2/D3 支援硬體外部中斷 INT0/INT1）===
const int PIN_ENC_L_A = 2;  // INT0
const int PIN_ENC_L_B = 4;
const int PIN_ENC_R_A = 3;  // INT1
const int PIN_ENC_R_B = 5;

const int ENC_L_SIGN = 1;   // 若往前推車但 ticks 遞減，改為 -1
const int ENC_R_SIGN = -1;  // 差速車左右馬達對稱安裝，通常一邊反向

// === 4 個藥格開鎖繼電器／MOSFET 腳位（高電位觸發）===
const int BOX_PINS[4] = { A0, A1, A2, A3 };
const unsigned long BOX_PULSE_MS = 500;

// === 安全參數 ===
const unsigned long CMD_TIMEOUT_MS = 500;  // 超過 0.5 秒沒收到速度指令即自動停機
const int MIN_EFFECTIVE_PWM = 45;          // 克服 520 減速齒輪靜摩擦與 L298N 壓降的最小啟動 PWM

volatile long leftTicks = 0;
volatile long rightTicks = 0;

unsigned long lastCmdMs = 0;
bool isStopped = true;
bool hwEstopLatched = false;

// 藥格非阻塞計時
int activeBoxIdx = -1;
unsigned long boxOffAtMs = 0;

// 序列埠行緩衝
char rxBuf[64];
uint8_t rxLen = 0;

#if HAS_ENCODERS
void isrLeftEnc() {
  int b = digitalRead(PIN_ENC_L_B);
  leftTicks += (b == HIGH ? ENC_L_SIGN : -ENC_L_SIGN);
}

void isrRightEnc() {
  int b = digitalRead(PIN_ENC_R_B);
  rightTicks += (b == HIGH ? ENC_R_SIGN : -ENC_R_SIGN);
}
#endif

void driveSingleMotor(int pinEn, int pinInA, int pinInB, int pwm, bool invert) {
  if (invert) {
    pwm = -pwm;
  }
  pwm = constrain(pwm, -255, 255);

  if (pwm == 0) {
    // 滑行停止；急停由 brakeAll() 執行短接剎車
    digitalWrite(pinInA, LOW);
    digitalWrite(pinInB, LOW);
    analogWrite(pinEn, 0);
    return;
  }

  int mag = abs(pwm);
  if (mag < MIN_EFFECTIVE_PWM) {
    mag = MIN_EFFECTIVE_PWM;
  }

  if (pwm > 0) {
    digitalWrite(pinInA, HIGH);
    digitalWrite(pinInB, LOW);
  } else {
    digitalWrite(pinInA, LOW);
    digitalWrite(pinInB, HIGH);
  }
  analogWrite(pinEn, mag);
}

void brakeAll() {
  // L298N IN1=IN2=HIGH + EN=255 為短接剎車（比純斷電更快停穩）
  digitalWrite(PIN_IN1, HIGH);
  digitalWrite(PIN_IN2, HIGH);
  analogWrite(PIN_ENA, 255);

  digitalWrite(PIN_IN3, HIGH);
  digitalWrite(PIN_IN4, HIGH);
  analogWrite(PIN_ENB, 255);

  delay(60);

  // 停穩後釋放避免線圈持續發熱
  digitalWrite(PIN_IN1, LOW);
  digitalWrite(PIN_IN2, LOW);
  analogWrite(PIN_ENA, 0);

  digitalWrite(PIN_IN3, LOW);
  digitalWrite(PIN_IN4, LOW);
  analogWrite(PIN_ENB, 0);
  isStopped = true;
}

void triggerBox(int boxId) {
  if (boxId < 1 || boxId > 4) {
    Serial.println(F("ERR BOX_RANGE"));
    return;
  }
  // 安全保護：行駛中禁止開藥格
  if (!isStopped) {
    Serial.println(F("ERR MOVING"));
    return;
  }
  // 先關閉前一個
  if (activeBoxIdx >= 0) {
    digitalWrite(BOX_PINS[activeBoxIdx], LOW);
  }
  activeBoxIdx = boxId - 1;
  digitalWrite(BOX_PINS[activeBoxIdx], HIGH);
  boxOffAtMs = millis() + BOX_PULSE_MS;
  Serial.print(F("OK BOX "));
  Serial.println(boxId);
}

void handleLine(char *line) {
  // 去掉前後空白
  while (*line == ' ' || *line == '\t') line++;
  if (*line == '\0') return;

  if (strncmp(line, "PING", 4) == 0) {
    Serial.println(F("PONG"));
    return;
  }

  if (strncmp(line, "STOP", 4) == 0) {
    brakeAll();
    Serial.println(F("OK STOP"));
    return;
  }

  if (strncmp(line, "RESET_ESTOP", 11) == 0) {
#if HAS_HW_ESTOP
    if (digitalRead(PIN_HW_ESTOP) == LOW) {
      Serial.println(F("ERR ESTOP_STILL_PRESSED"));
      return;
    }
#endif
    hwEstopLatched = false;
    Serial.println(F("OK RESET_ESTOP"));
    return;
  }

  if (strncmp(line, "IMU", 3) == 0) {
#if HAS_MPU6050
    Wire.beginTransmission(MPU_ADDR);
    Wire.write(0x3B);
    Wire.endTransmission(false);
    Wire.requestFrom(MPU_ADDR, (uint8_t)14, (uint8_t)true);
    int16_t ax = (Wire.read() << 8) | Wire.read();
    int16_t ay = (Wire.read() << 8) | Wire.read();
    int16_t az = (Wire.read() << 8) | Wire.read();
    Wire.read(); Wire.read(); // 略過溫度
    int16_t gx = (Wire.read() << 8) | Wire.read();
    int16_t gy = (Wire.read() << 8) | Wire.read();
    int16_t gz = (Wire.read() << 8) | Wire.read();
    Serial.print(F("IMU "));
    Serial.print(ax); Serial.print(' '); Serial.print(ay); Serial.print(' '); Serial.print(az); Serial.print(' ');
    Serial.print(gx); Serial.print(' '); Serial.print(gy); Serial.print(' '); Serial.println(gz);
#else
    Serial.println(F("ERR NO_IMU"));
#endif
    return;
  }

  if (strncmp(line, "ENC", 3) == 0) {
    noInterrupts();
    long l = leftTicks;
    long r = rightTicks;
    interrupts();
    Serial.print(F("ENC "));
    Serial.print(l);
    Serial.print(' ');
    Serial.println(r);
    return;
  }

  if (strncmp(line, "RSTENC", 6) == 0) {
    noInterrupts();
    leftTicks = 0;
    rightTicks = 0;
    interrupts();
    Serial.println(F("OK RSTENC"));
    return;
  }

  if (line[0] == 'V' && line[1] == ' ') {
    if (hwEstopLatched) {
      brakeAll();
      Serial.println(F("ERR HW_ESTOP_LATCHED"));
      return;
    }
    int lPwm = 0;
    int rPwm = 0;
    if (sscanf(line + 2, "%d %d", &lPwm, &rPwm) == 2) {
      int lAdj = (int)round(lPwm * LEFT_MOTOR_TRIM);
      int rAdj = (int)round(rPwm * RIGHT_MOTOR_TRIM);
      driveSingleMotor(PIN_ENA, PIN_IN1, PIN_IN2, lAdj, INVERT_LEFT_MOTOR);
      driveSingleMotor(PIN_ENB, PIN_IN3, PIN_IN4, rAdj, INVERT_RIGHT_MOTOR);
      lastCmdMs = millis();
      isStopped = (lPwm == 0 && rPwm == 0);
      Serial.println(F("OK V"));
    } else {
      Serial.println(F("ERR V_FORMAT"));
    }
    return;
  }

  if (strncmp(line, "BOX ", 4) == 0) {
    int boxId = atoi(line + 4);
    triggerBox(boxId);
    return;
  }

  Serial.println(F("ERR UNKNOWN"));
}

void setup() {
  Serial.begin(115200);

  pinMode(PIN_ENA, OUTPUT);
  pinMode(PIN_IN1, OUTPUT);
  pinMode(PIN_IN2, OUTPUT);
  pinMode(PIN_ENB, OUTPUT);
  pinMode(PIN_IN3, OUTPUT);
  pinMode(PIN_IN4, OUTPUT);
  brakeAll();

  for (int i = 0; i < 4; i++) {
    pinMode(BOX_PINS[i], OUTPUT);
    digitalWrite(BOX_PINS[i], LOW);
  }

#if HAS_HW_ESTOP
  pinMode(PIN_HW_ESTOP, INPUT_PULLUP);
#endif

#if HAS_MPU6050
  Wire.begin();
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x6B);  // PWR_MGMT_1 喚醒 MPU6050
  Wire.write(0x00);
  Wire.endTransmission(true);
#endif

#if HAS_ENCODERS
  pinMode(PIN_ENC_L_A, INPUT_PULLUP);
  pinMode(PIN_ENC_L_B, INPUT_PULLUP);
  pinMode(PIN_ENC_R_A, INPUT_PULLUP);
  pinMode(PIN_ENC_R_B, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(PIN_ENC_L_A), isrLeftEnc, RISING);
  attachInterrupt(digitalPinToInterrupt(PIN_ENC_R_A), isrRightEnc, RISING);
#endif

  lastCmdMs = millis();
  Serial.println(F("READY MEDBOT_UNO_L298N"));
}

void loop() {
#if HAS_HW_ESTOP
  // 0. 最高優先級：實體急停按鈕檢查（低電位觸發並鎖定）
  if (digitalRead(PIN_HW_ESTOP) == LOW) {
    if (!hwEstopLatched) {
      brakeAll();
      hwEstopLatched = true;
      Serial.println(F("EVENT HW_ESTOP"));
    }
  }
#endif

  // 1. 讀取序列埠指令
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      rxBuf[rxLen] = '\0';
      handleLine(rxBuf);
      rxLen = 0;
    } else if (rxLen < sizeof(rxBuf) - 1) {
      rxBuf[rxLen++] = c;
    }
  }

  unsigned long now = millis();

  // 2. 通訊逾時自動剎車（Watchdog）
  if (!isStopped && (now - lastCmdMs > CMD_TIMEOUT_MS)) {
    brakeAll();
    Serial.println(F("WARN WATCHDOG_STOP"));
  }

  // 3. 藥格開鎖脈衝自動關閉（避免線圈過熱燒毀）
  if (activeBoxIdx >= 0 && (long)(now - boxOffAtMs) >= 0) {
    digitalWrite(BOX_PINS[activeBoxIdx], LOW);
    activeBoxIdx = -1;
  }
}
