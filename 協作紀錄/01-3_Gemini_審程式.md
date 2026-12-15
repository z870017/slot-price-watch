# 01-3 審程式（Gemini／gemini-flash-latest 免費 Key）2026-12-15

1. 位置：`scraper/parse.py` 第 274–282 行（`parse_list_page`）
   問題：在商品連結迴圈中已計算出最合適的容器與資訊（`best`），但迴圈結束後卻重新執行 `container = _minimal_container(anchors[0], raw_hrefs)` 覆蓋。若商品的第 0 個連結是純文字按鈕（例如卡片底部的「看詳細」），計算出的容器範圍可能極小且不包含商品照片，導致傳入 `_extract_image` 的容器失真，漏抓圖片；同時造成重複 DOM 遍歷。
   依據：程式碼邏輯瑕疵。最佳容器應隨 `best` 一併保留。
   嚴重程度：必須修

2. 位置：`scraper/parse.py` 第 211–213 行（`_minimal_container`）與第 310–327 行（`_extract_image`）
   問題：`_minimal_container` 的終止條件為「只要找到價格就 break 停止往上擴展」。若商品卡片的 DOM 結構為照片在獨立區塊、價格與名稱在文字區塊，`_minimal_container` 會提早在文字區塊終止，回傳的容器不包含照片節點；此時若照片本身沒有被 `anchors`（商品連結）包裹，`_extract_image` 便完全抓不到任何候選圖片。
   依據：邊界情況（通用解析與特徵截斷限制）。容器為了防價格污染而提早 break，導致作為圖片容器時遺失平級圖片。
   嚴重程度：必須修

3. 位置：`scraper/parse.py` 第 291–307 行（`ICON_HINTS` 與 `_looks_like_icon`）
   問題：小圖示過濾條件不足。`ICON_HINTS` 僅包含少數英文檔名，中古機台網站常見的「送料無料」（如 `souryou.gif`）、「NEW」（`new.gif`）、「SALE」（`sale.gif`）、「コイン不要機」或製造商商標等常駐於卡片上方，且大多未設定小於 50 的 inline `width`/`height` 屬性。這些標籤圖片在 DOM 順序中通常排在商品主圖前方，會優先通過檢查被誤當成機台商品圖。
   依據：需求審查重點（「小圖示被誤當商品圖」）。
   嚴重程度：必須修

4. 位置：`scraper/sites.py` 第 300–304 行
   問題：程式碼實作與註解意圖相反。註解註明「列表頁已經拿到的圖片優先；明細頁沒圖時不要把它蓋成空的」，但程式碼寫為 `if not detail.get("image"): detail["image"] = item.get("image", "")`，後續再以 `item.update(detail)` 更新。當明細頁存在 `og:image` 時，條件不成立，列表頁抓到的圖片會被明細頁的圖片直接覆蓋。
   依據：註解邏輯與程式碼指派邏輯衝突；違反確認單以列表頁順便取得為主之精神。
   嚴重程度：建議修

5. 位置：`scraper/parse.py` 第 287–300 行（`IMG_ATTRS` 與 `_img_url`）
   問題：延遲載入屬性缺少對 `srcset` 及 `data-srcset` 的支援。若店家採用現代響應式延遲載入套件（真實圖片放於 `data-srcset`，`src` 填入透明佔位圖且檔名未被 `ICON_HINTS` 命中），程式會直接取到佔位圖網址。
   依據：需求審查重點（「延遲載入圖」）。
   嚴重程度：建議修

6. 位置：`scraper/db.py` 第 197 行、第 237 行（`load_site_fallback`、`load_observations`）
   問題：diff 僅在 dict 映射加入 `"image_url": r["image_url"] or ""`，但未見到對應 SQL `SELECT` 語句的修改。若原函式的 SQL 為列舉欄位（如 `SELECT site, url, raw_name, price, sold_out ...`），執行時存取 `r["image_url"]` 將因 SQLite Row 找不到該 key 而拋出例外崩潰。
   依據：diff 資訊不完整，存在回傳欄位與查詢語句不一致的風險。
   嚴重程度：建議修

7. 位置：`docs/index.html` 第 420–427 行（`thumbHtml`）
   問題：`thumbHtml` 渲染 `<a href="${escapeHtml(im.url)}">` 時，僅使用 `escapeHtml` 處理。若抓取到的 `im.url` 包含 `javascript:` 偽協議，`escapeHtml` 不會轉義冒號或阻擋協議，訪客點擊小圖時會觸發 XSS。
   依據：需求審查重點（「XSS」）。
   嚴重程度：建議修

8. 位置：`scraper/matcher.py` 第 201–215 行（`_pick_image`）
   問題：當優先店家（例如 ホームスロット）有比價展示的商品（`shown`）但該商品無圖時，若同站存在其他成員（例如售完商品或配件）有圖，函式會直接回傳該其他筆的圖片並立即終止搜尋。這導致次優先店家（例如 A-SLOT）即使有完整對應的當前機台圖片，也會被優先店家的同站不同商品圖片截斷覆蓋，造成圖文不符。
   依據：需求確認單第一條第 4 點（固定順序且需對應當前機台）。
   嚴重程度：建議修
