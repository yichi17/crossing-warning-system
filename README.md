# crossing — 平交道安全警示系統

嵌入式系統專題，採混合模擬：Raspberry Pi Pico 2 W 執行 FreeRTOS 韌體，驅動麵包板上的實體柵欄（伺服馬達）、警示燈、軌道旁號誌、警鈴與緊急按鈕；列車、受困車輛與感測器讀值由筆電上的模擬器產生，經 USB 序列埠送給 Pico。事件另經 Wi-Fi（MQTT）上傳紀錄。

## 文件

- [系統架構](docs/architecture.md)、[需求規格](docs/requirements.md)、[韌體設計](docs/design.md)、[介面協定](docs/protocol.md)
- [硬體與接線](docs/hardware.md)、[Demo 與量測流程](docs/demo.md)、[量測報告](docs/results/measurements.md)
- [模擬器說明](simulator/README.md)

## 建置與測試

### 電腦端單元測試

只需要電腦上的 C 編譯器與 CMake（3.20 以上），第一次執行會自動下載 Unity 測試框架：

```sh
cmake -S firmware/test -B build-host && cmake --build build-host && ctest --test-dir build-host --output-on-failure
```

只跑單一測試：`ctest --test-dir build-host -R <測試名稱> --output-on-failure`

### 韌體編譯

需要 Pico SDK 與 FreeRTOS-Kernel，並設定 `PICO_SDK_PATH`、`FREERTOS_KERNEL_PATH`：

```sh
cmake -S firmware -B build -DPICO_BOARD=pico2_w && cmake --build build
```

產出的燒錄檔為 `build/crossing.uf2`。
