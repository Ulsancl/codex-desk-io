# PDF 출력 차이와 조사 보고서 확인

## 같은 표시인지 대조하기

확인할 로컬 PDF 두 개와 대상 쪽을 명시한다. `compare_pdf`는 절대 경로 `reference`와 `actual`, 그리고 `pages` 또는 `all_pages: true`를 받는다. 기준 파일과 결과 파일의 순서를 유지한다. 페이지 번호는 1부터 센다. 사용자가 허용한 범위를 넘겨 다른 쪽을 요청하지 않는다.

```powershell
node jarvis.mjs compare-pdf "기준.pdf" "복구본.pdf" --page 1 --page 2
node jarvis.mjs compare-pdf "기준.pdf" "복구본.pdf" --all-pages --dpi 144
```

| 확인 항목 | 해석 |
|---|---|
| `bytes_equal` | 두 파일의 바이트 전체가 같은지 표시한다. 문서 정보나 생성 시각만 달라도 거짓일 수 있다. |
| `whole_document` | 선택한 범위가 두 파일의 모든 페이지를 포함했는지 나타낸다. |
| `text_layer_equal` | 해당 쪽의 PDF 글자층 문자열이 같은지 나타낸다. 글자층이 양쪽 모두 비어 있으면 `both_text_layers_empty`도 참이다. |
| `changed_pixels` | 표시된 RGB 픽셀 중 한 가지 이상의 색상 값이 다른 픽셀 수다. |
| `box` | 같은 해상도에서 차이가 있는 모든 픽셀을 둘러싼 최소 직사각형이다. 왼쪽 위가 원점이고 순서는 `[왼쪽, 위, 너비, 높이]`다. 차이가 없으면 `null`이다. |

`verified`는 지정한 페이지의 글자층과 화면이 모두 일치한 경우다. `different`는 차이가 확인된 경우다. CLI 종료값은 각각 0과 1이다. 권한과 형식, 크기, 보호 상태 등으로 대조할 수 없으면 `stopped`와 종료값 2가 나온다. 해당 PDF에 다른 프로그램으로 접근해 제한을 우회하지 않는다.

기본 응답에는 원문이나 이미지가 포함되지 않는다. 차이의 원인을 확인해야 할 때는 같은 `dpi`로 [페이지 읽기](pdf.md)에서 해당 쪽을 선택한다. `box`를 검토해 허용된 부분만 `regions[].crop`에 넣고 필요한 가림을 적용한다. 글자층이 없는 스캔은 화면 차이만으로 글자를 판독할 수 없다.

## Word 조사 결과와 실제 PDF를 대조하기

[표 조사](workflow.md)로 만든 Word와 해당 PDF에 적용한다. 일반 양식이나 스캔은 위의 파일 간 비교를 사용한다.

```powershell
node jarvis.mjs review evidence.json --word "조사.docx" --word-pdf "조사.pdf"
node jarvis.mjs review evidence.json --word "복구.docx" --word-pdf "복구.pdf" --reference-pdf "기준.pdf"
```

MCP에서는 `review_files`에 `word`와 `word_pdf`를 함께 지정한다. 시각적 차이도 확인할 때는 신뢰할 수 있는 별도 출력의 `reference_pdf`를 추가한다. 한 파일을 두 인수에 반복 지정하지 않는다. `pages`는 기존의 원표 입력을 뜻한다. PDF는 지정한 보고서 전체를 읽는다.

- 원래 근거와 추출 위치, 계획, 실제 Word의 문단·표와 출처 링크를 먼저 대조한다. 원표를 직접 다시 계산하려면 [표 파일도 함께 지정](check-results.md)한다.
- Word 본문의 공백을 제외한 글자 순서와 숫자 묶음, 용지 크기와 각 쪽의 아래쪽 페이지 번호를 PDF와 비교한다. 화면에서 숫자 두 칸이 한 숫자로 붙었다면 글자를 이어 붙인 결과만 같아도 중단한다. 다단 본문, 여러 구역, 다른 쪽 번호 방식이나 반복 표제는 별도 검토가 필요할 수 있다.
- `print_check.visual_checked`가 거짓이면 공백, 색과 그림, 글꼴이나 배치가 맞다고 보고하지 않는다. 별도 기준 PDF가 있으면 144dpi의 전체 페이지와 글자층도 대조한다.
- 출력 양식과 쪽 번호가 다르면 `CHECK_PRINT_LAYOUT` 또는 `CHECK_PAGE_NUMBER`, 숫자나 본문이 바뀌면 `PDF_NUMBERS_CHANGED` 또는 `PDF_TEXT_CHANGED`다. `PRINT_REFERENCE_CHANGED`가 나오면 `compare-pdf`로 차이가 있는 페이지와 위치를 확인한다. 확인할 파일이 달라지면 `receipt`도 달라진다.

## 한도

PDF는 하나당 32MiB, 한 번에 16쪽, 72~216dpi다. 한 쪽은 최대 16,777,216픽셀, 선택 범위 합계는 한 파일당 최대 50,331,648픽셀이다. 큰 문서는 승인된 페이지를 나눠 비교한다. 같은 크기와 회전 방향이 필요하다. 그림을 늘리거나 맞지 않는 영역을 잘라 같게 만들지 않는다.

PDFium과 Pillow로 표준 페이지를 표시한다. 양식이 있거나 보호된 PDF는 보류한다. 주석은 표시하지 않고 링크, 첨부 파일, 스크립트를 열지 않는다. 같은 해상도의 표시 일치는 전자서명, 링크 대상, 원문 출처, 실물 인쇄 결과나 다른 PDF 뷰어의 표시까지 보증하지 않는다.
