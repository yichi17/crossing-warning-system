# 測試與量測工具

在電腦上執行，只使用 Python 標準函式庫（Python 3.10 以上）。語音與通知提示使用 macOS 的 `say`、`osascript`。

| 工具 | 用途 | 使用時機 |
| --- | --- | --- |
| `serial_scenario.py` | 暫代模擬器經序列埠送出訊息，檢查韌體的每一行回傳 | 韌體修改後的實機驗證（模擬器須關閉） |
| `demo_check.py` | 檢查模擬器與 MQTT 的紀錄；`--follow` 即時唸出操作提示 | 全系統測試與 Demo |
| `measure.py` | 由模擬器紀錄計算三項延遲，存成 CSV | [延遲量測](../docs/results/measurements.md) |

各工具的完整選項見檔頭說明，操作流程見 [docs/demo.md](../docs/demo.md)，檢查項目的設計見 [docs/design.md](../docs/design.md) 第 4 節。

單元測試在 repo 根目錄執行：

```sh
python3 -m unittest discover -s tools/tests
```
