# crossing — 平交道安全警示系統

嵌入式系統期末專題。採方案 3（混合模擬）：Raspberry Pi Pico 2 W 執行 FreeRTOS 韌體，驅動麵包板上的實體柵欄（伺服馬達）、警示燈、軌道旁號誌、警鈴與緊急按鈕；列車、受困車輛與感測器讀值由筆電上的模擬器產生，經 USB 序列埠送給 Pico。事件另經 Wi-Fi（MQTT）上傳紀錄。

詳細內容見[執行計畫書](docs/plan/平交道安全警示系統執行計畫書.md)。

## 分工

| 角色 | 負責人 | 範圍 | 程式位置 |
| --- | --- | --- | --- |
| A：模擬器與展示 | 戴卓彥 | 平交道動畫、虛擬感測器、情境腳本、`mqtt_logger.py` | `simulator/` |
| B：硬體與 I/O | 吳柏霖 | 接線、實體元件驅動、Pico 端序列埠通訊 | `firmware/hw_io.c`、`firmware/sim_link.c`／`.h` |
| C：韌體與 RTOS | 黃羿齊 | 狀態機、FreeRTOS tasks、safety、MQTT、量測 | `firmware/` 其餘部分 |

三人之間只透過共用介面連接：`docs/protocol.md`（序列埠與 MQTT 格式）、`firmware/events.h`、`firmware/hw_io.h`。共用介面定案後若要修改，需三人同意。

## 目錄結構

```text
crossing-waring-system/
├─ docs/
│  ├─ plan/            執行計畫書
│  ├─ protocol.md      序列埠與 MQTT 格式（共用介面）
│  └─ specs/firmware/  韌體規格：requirements.md、design.md、tasks.md
├─ firmware/
│  ├─ events.h、hw_io.h       共用介面
│  ├─ hw_io.c、sim_link.c/.h  吳柏霖
│  ├─ src/
│  │  ├─ core/        純 C 邏輯（狀態機、受困判定、逾時偵測），可在電腦上測試
│  │  └─ rtos/        FreeRTOS tasks、輸出層、safety、MQTT
│  └─ test/           電腦端單元測試（Unity）
└─ simulator/          電腦端模擬器（Python）
```

## 文件

- [執行計畫書](docs/plan/平交道安全警示系統執行計畫書.md)：分工、介面、時程、Demo 腳本
- [介面協定](docs/protocol.md)：序列埠訊息與 MQTT 事件格式
- 韌體規格：[需求](docs/specs/firmware/requirements.md)、[設計](docs/specs/firmware/design.md)、[任務清單](docs/specs/firmware/tasks.md)

## 建置與測試

### 電腦端單元測試

只需要電腦上的 C 編譯器與 CMake（3.20 以上），第一次執行會自動下載 Unity 測試框架：

```sh
cmake -S firmware/test -B build-host && cmake --build build-host && ctest --test-dir build-host --output-on-failure
```

只跑單一測試：`ctest --test-dir build-host -R <測試名稱> --output-on-failure`

### 韌體編譯

> 尚未建立：`firmware/CMakeLists.txt` 於 tasks.md 的 T9 加入。

需要 Pico SDK 與 FreeRTOS-Kernel，並設定 `PICO_SDK_PATH`、`FREERTOS_KERNEL_PATH`：

```sh
cmake -S firmware -B build -DPICO_BOARD=pico2_w && cmake --build build
```

產出的燒錄檔為 `build/crossing.uf2`。

## 協作方式

- repo 由黃羿齊統一管理（commit、PR、merge）。
- 組員的程式以檔案交付，由黃羿齊匯入，commit 訊息註明來源與日期；需要修改時由組員改完再交付。
- 共用介面的確認以訊息取得，記錄在對應 PR 的留言後才 merge。
- 送往 USB 序列埠的除錯輸出一律以 `LOG,` 開頭，模擬器會忽略。
