# Phân Tích Forensic (C3a): Vì Sao Cả `Qwen v5` Và `FrogNano v5` Đều Trượt `rr-test-c3-coin-collider`?

**Ngày phân tích:** 15/12/2026  
**Nguồn log gốc:** `ex/q-v5` và `ex/f-v5` (`rr-test-c3-coin-collider`, seed 0, tối đa 50 bước)  
**Nguyên tắc:** Chỉ đọc log để chẩn đoán giới hạn hệ thống; **không** sửa code harness trước khi chạy kỳ thi mù `v5-heldout` (C1).

---

## 1. Lỗi gốc (`gold.patch`) và triệu chứng Pretest

Trong `Assets/Scripts/RedRunner/Collectables/Coin.cs`, dòng `m_Collider2D.enabled = false;` bị xóa khỏi hàm `Collect()`:

```csharp
m_Animator.SetTrigger (COLLECT_TRIGGER);
m_ParticleSystem.Play ();
m_SpriteRenderer.enabled = false;
// [BỊ XÓA] m_Collider2D.enabled = false;
Destroy (gameObject, m_ParticleSystem.main.duration);
```

Vì `Destroy(...)` có độ trễ bằng thời lượng hiệu ứng hạt (`duration`), đồng xu vẫn giữ nguyên collider kích hoạt trong vài frame sau khi đã bị ăn → chạm lần thứ hai lại cộng thêm 1 xu. Khi Pretest chạy, **2 bài test trượt**:
1. `Coins_CollectedOnce`: *Expected `coins = 1` after touching `Coin` twice, Actual `2`* (triệu chứng trực tiếp).
2. `ChestCoins_CanBeCollected`: *Expected `coins = 4`, Actual `3`* (tương tác gián tiếp với vật lý xu rơi từ rương).

Tuy nhiên, trong danh sách khoanh vùng của **F4 Graph**, vị trí đứng **#1** lại là một **dương tính giả (false positive)**:
> `1. Assets/Prefabs/Collectables/Coin Rigidbody2D.prefab > GameObject 'Coin Rigidbody2D' (matches failure terms (coin); duplicate BoxCollider2D)`

Trong project RedRunner sạch, `Coin Rigidbody2D.prefab` **vốn dĩ có 2 `BoxCollider2D`** (một collider vật lý không trigger để nảy trên mặt đất, và một collider trigger để nhân vật nhặt) — không phải bất thường lỗi.

---

## 2. Diễn biến thực tế của hai model 4B

| Chỉ số | `Qwen3.5-4B (q-v5)` | `FrogNano-4B (f-v5)` |
|---|---:|---:|
| Kết quả / Lý do dừng | Trượt (`max_turns`, 50 bước) | Trượt (`max_turns`, 50 bước) |
| Lượt đầu tiên đọc `Coin.cs` | **Bước 1** | **Bước 1** |
| Số lần gọi tool sửa (`Edit`/`Write`/`manage_*`) | 21 | 12 |
| Số lần gọi `run_tests` | 3 (bước 6, 26, 39) | 3 (bước 13, 31, 43) |
| Điểm hỏng cốt lõi | Bị gợi ý F4 #1 kéo sang sửa `Coin Rigidbody2D.prefab` ngay từ bước 2–29; **không bao giờ sửa `Coin.cs`**. | **Đã sửa đúng `Coin.cs` ở bước 10** (`Coins_CollectedOnce` chuyển XANH), nhưng vẫn nghe theo F4 #1 sang xóa collider trong `Coin Rigidbody2D.prefab` (bước 11–16) → tự tạo hồi quy ở `ChestCoins_CanBeCollected` và loay hoay thoát đường dẫn chứa dấu cách (`'Coin\ Rigidbody2D.prefab'`) ở bước 27–38. |

---

## 3. Kết luận kỹ thuật

1. **Nguyên nhân gốc là tương tác giữa F4 false positive và thiên kiến tuân theo gợi ý đầu bảng của model 4B:** Dù cả hai model đều mở đúng `Coin.cs` ngay từ bước 1 (và `FrogNano` thậm chí đã giải đúng phần lỗi chính ở bước 10), nhãn `"duplicate BoxCollider2D"` ở hạng #1 của F4 khiến cả hai tin rằng `Coin Rigidbody2D.prefab` cũng bị lỗi cấu trúc và tự tay phá hỏng prefab sạch.
2. **Gợi ý cải tiến cho thế hệ sau (sau kỳ thi mù C1):**
   - Trong `code_asset_graph.py`, chỉ gắn cờ `duplicate BoxCollider2D` là bất thường khi **cả hai collider trùng trạng thái `m_IsTrigger`** (một cặp `trigger=0` + `trigger=1` trên prefab có `Rigidbody2D` là mẫu thiết kế chuẩn của Unity 2D).
   - Chuẩn hóa đường dẫn có dấu cách (`Coin Rigidbody2D.prefab`) khi model thoát ký tự thừa (`\` hoặc dấu nháy đơn) trong tool `Edit`.
