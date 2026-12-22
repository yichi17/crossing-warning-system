# 平交道安全警示系統

[![CI](https://github.com/yichi17/crossing-warning-system/actions/workflows/ci.yml/badge.svg)](https://github.com/yichi17/crossing-warning-system/actions/workflows/ci.yml)

以 Raspberry Pi Pico 2 W 與 FreeRTOS 實作的平交道控制系統：偵測列車接近、放下柵欄、判定車輛受困並要求列車停車，感測器或程式故障時自動進入安全狀態。

系統採混合模擬。韌體在真實硬體上執行，驅動麵包板上的柵欄伺服、警示燈、號誌、警鈴與緊急按鈕；列車、車輛與感測器讀值由電腦端模擬器經 USB 提供，因此各種情境可以精準地重複觸發。

![車輛受困情境：號誌轉紅，列車停在停車線前](docs/images/simulator-emergency.png)

*模擬器畫面：車輛受困，號誌轉紅，列車停在停車線前（此圖以內建的假 Pico 執行）。*

![麵包板實機：Pico 2 W、LED、蜂鳴器、按鈕與柵欄伺服](docs/images/breadboard.jpg)

*麵包板實機：Pico 2 W 驅動 LED、蜂鳴器與柵欄伺服（MG90S），伺服與蜂鳴器由外部 5 V 變壓器供電。*

## 功能

- **列車偵測與警示**：列車接近時，兩組警示燈交替閃爍、警鈴響起，3 秒後平順放下柵欄。
- **受困偵測**：柵欄放下後以 ToF 距離判定車輛受困，號誌轉紅要求列車停車；車輛離開後自動恢復。
- **緊急按鈕**：按下立即轉紅並放下柵欄，須再按一次並按住 2 秒才解除。
- **故障安全**：ToF 讀值中斷或 task 卡住時，柵欄放下、號誌紅燈、持續警示，只能重新開機解除。
- **事件紀錄**：狀態與事件經 Wi-Fi（MQTT）上傳；斷網不影響平交道功能。

## 系統架構

```mermaid
flowchart LR
  SIM["電腦：模擬器<br/>列車、車輛、虛擬感測器"]
  PICO["Pico 2 W：FreeRTOS 韌體<br/>狀態機、受困判定、安全監控"]
  BOARD["麵包板<br/>柵欄、警示燈、號誌、警鈴、按鈕"]
  LOG["電腦：Mosquitto<br/>事件紀錄"]
  SIM -- "感測器讀值（USB）" --> PICO
  PICO -- "柵欄、燈號、狀態（USB）" --> SIM
  PICO -- "驅動" --> BOARD
  BOARD -- "緊急按鈕（中斷）" --> PICO
  PICO -- "MQTT（Wi-Fi）" --> LOG
```

所有判斷都在 Pico 上進行，模擬器畫面只顯示 Pico 的回傳。狀態機、task 分工與安全機制見[系統架構](docs/architecture.md)。

## 技術堆疊

| 部分 | 使用的技術 |
| --- | --- |
| 韌體 | C11、Pico SDK 2.2.0、FreeRTOS（單核）、CMake |
| 硬體 | Raspberry Pi Pico 2 W（RP2350）、MG90S 伺服、LED、有源蜂鳴器、按鈕 |
| 模擬器 | Python、pygame-ce、pyserial |
| 通訊 | USB 序列埠（文字協定）、Wi-Fi、MQTT（韌體用 lwIP，電腦端用 Mosquitto 與 paho-mqtt） |
| 測試 | Unity 與 CTest、pytest、unittest、GitHub Actions |

## 量測結果

| 項目 | 筆數 | 平均 | 最大 |
| --- | --- | --- | --- |
| 警示啟動延遲 | 29 | 2.37 ms | 4.27 ms |
| 受困偵測反應時間（含連續 3 筆讀值確認） | 10 | 101.70 ms | 104.61 ms |
| 緊急事件搶占延遲 | 10 | 2.16 ms | 4.35 ms |

在實體 Pico 2 W 上量測，時間包含 USB 傳輸。方法與逐筆數據見[量測報告](docs/results/measurements.md)。

## 快速開始

### 取得程式碼

```sh
git clone https://github.com/yichi17/crossing-warning-system.git
cd crossing-warning-system
```

以下每段指令都從倉庫根目錄開始執行。

### 沒有硬體：執行模擬器

需要 Python 3.10 以上（建議 3.12）。以下為 macOS 指令，Windows 見[模擬器說明](simulator/README.md)。

```sh
cd simulator
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py --fake
```

### 直接燒錄已編譯的韌體

從 [Releases](https://github.com/yichi17/crossing-warning-system/releases/latest) 下載 `crossing-no-network.uf2`。此版本不含網路功能，不會上傳 MQTT 事件；需要 MQTT 時請依下一節自行編譯。

```sh
picotool load -f -x crossing-no-network.uf2
```

### 編譯與燒錄韌體

需要 CMake、ARM GCC 工具鏈、picotool、[Pico SDK](https://github.com/raspberrypi/pico-sdk) 2.2.0 與 [FreeRTOS-Kernel](https://github.com/raspberrypi/FreeRTOS-Kernel)（raspberrypi 版本，含 RP2350 port），並設定 `PICO_SDK_PATH` 與 `FREERTOS_KERNEL_PATH`。

```sh
cmake -S firmware -B build -DPICO_BOARD=pico2_w && cmake --build build
picotool load -f -x build/crossing.uf2
```

- 使用 MQTT 時，先將 `firmware/comm_secrets.example.h` 複製為 `firmware/comm_secrets.h` 並填入 Wi-Fi 與 broker 設定；沒有此檔時會編出不含網路功能的版本。
- 接線與材料見[硬體與接線](docs/hardware.md)；`build/crossing_hwtest.uf2` 可逐一測試每個元件。
- 完整的 Demo 步驟見 [Demo 與量測流程](docs/demo.md)。

## 測試

韌體邏輯（在電腦上執行，首次會下載 Unity）：

```sh
cmake -S firmware/test -B build-host && cmake --build build-host && ctest --test-dir build-host --output-on-failure
```

模擬器：

```sh
cd simulator && .venv/bin/python -m pytest -q
```

測試與量測工具：

```sh
python3 -m unittest discover -s tools/tests
```

以上測試在每次 PR 與合併到 `main` 時由 GitHub Actions 自動執行。韌體編譯與實機行為不在 CI 範圍內，實機測試見 [tools/](tools/README.md)。

## 目錄結構

```text
crossing-warning-system/
├─ firmware/
│  ├─ include/      共用標頭：事件、硬體 I/O、序列埠介面
│  ├─ src/core/     純 C 邏輯：狀態機、受困判定、逾時偵測
│  ├─ src/rtos/     FreeRTOS tasks、輸出層、安全監控、MQTT
│  ├─ src/hal/      實體元件驅動、模擬器序列埠通訊
│  ├─ src/hwtest/   接線測試韌體
│  └─ test/         電腦端單元測試
├─ simulator/       電腦端模擬器（Python、pygame）
├─ tools/           實機情境測試、紀錄檢查、延遲量測
└─ docs/            規格、設計與操作文件
```

## 已知限制與未來方向

目前的限制：

- **不偵測紅外線故障**：A 光束若永遠不回報遮斷，列車通過時柵欄不會放下。
- **ToF 視野有限**：只有一顆感測器、視野 25°，車輛停在平交道邊緣時可能看不到。
- **事件佇列滿時會遺失事件**：遺失的事件不會重送（實機紀錄中未曾發生），發生條件見[韌體設計](docs/design.md) 3.1。

可以改進的方向：

- 閒置時若 E 光束先被遮斷，即判定為紅外線故障並進入故障安全狀態。
- 增加 ToF 感測器，涵蓋整個平交道。
- 以實體的紅外線與 ToF 感測器取代模擬器提供的讀值。

完整說明見[需求規格](docs/requirements.md)的「已知限制」。

## 安全注意事項

- **僅供教學展示**：未經鐵路安全認證，不可用於真實的平交道。
- **Wi-Fi 帳密**：只寫在 `firmware/comm_secrets.h`，此檔已列入 `.gitignore`，不可提交。帳密會編入燒錄檔，因此含網路功能的 `build/crossing.uf2` 也不要公開。
- **MQTT 沒有加密與身分驗證**：Demo 用的 Mosquitto 設定允許匿名連線，只應在自己的手機熱點上使用。
- **網路無法控制平交道**：韌體只發布狀態與事件，不訂閱任何 MQTT 主題。

## 文件

| 文件 | 內容 |
| --- | --- |
| [系統架構](docs/architecture.md) | 組成、設計原則、狀態機、task 分工、安全機制 |
| [需求規格](docs/requirements.md) | 功能需求（EARS 格式）、參數、已知限制 |
| [韌體設計](docs/design.md) | 各模組與 task 的設計與取捨、測試設計 |
| [介面協定](docs/protocol.md) | 序列埠訊息、MQTT 格式、模擬器假設 |
| [硬體與接線](docs/hardware.md) | 實機照片、材料清單、腳位、電源 |
| [Demo 與量測流程](docs/demo.md) | 操作步驟、常見問題 |
| [量測報告](docs/results/measurements.md) | 延遲量測的方法、數據與解讀 |
| [模擬器說明](simulator/README.md) | 安裝、操作、紀錄格式 |

## 授權

本專案為課程專題，僅供學習與參考。
