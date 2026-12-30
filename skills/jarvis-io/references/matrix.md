# 상태표 그림과 기록표 대조

어느 행과 열이 서로 같은 항목인지를 먼저 정한다. 예를 들어 검토 단계와 문서명이 일치하는 칸을 연결하면 기록표에서 문서 순서가 바뀌어도 대조할 수 있다.

## 배포본 예제

저장소 루트에서 실행한다. 예제는 개인정보를 포함하지 않는 가상 자료다. `examples/markers.png`와 `examples/status-log.csv`는 행과 열 순서가 다르다.

```powershell
$inputs = @('--source','panel','examples/markers.png','--source','log','examples/status-log.csv')
$figure = @('--figure','panel','examples/markers.png','문서별 여섯 단계의 검토 표시')
node jarvis.mjs tables compare examples/status-review.json @inputs
node jarvis.mjs tables report examples/status-review.json result-folder @inputs @figure --previews
node jarvis.mjs tables verify examples/status-review.json result-folder @inputs @figure
```

- 36칸 중 33칸이 일치한다. 목록 점검의 문서 1, 문구 검토의 문서 3이 다르고 최종 검토의 문서 5에 기록이 하나 없다. `--details`를 붙인 `compare`는 각 원본의 값과 위치, 그림의 픽셀 범위를 반환한다.
- Excel은 전체 항목과 72개 원문 위치, Word는 먼저 확인할 항목을 보여 준다. 그림 전체를 포함해도 되는 경우에만 `@figure`를 두 명령에 추가한다. 표에서 선택한 부분만 열람할 수 있다면 생략한다.
- 그림에 대한 `--figure`는 원본과 검증값이 같아야 한다. 그림에 지정한 가림 영역은 같은 파일을 첨부할 때도 검게 표시된다. 비교가 끝난 후 파일을 보내거나 게시하는 작업은 별도다.

## 일반 교차표

`sources`에서 필요한 자료마다 `"layout":"matrix"`를 사용한다. 엑셀·워드·한글 HWP 5·HWPX·파워포인트·PDF·ODS·ODT·ODP·CSV·TSV에는 기존 [표 선택](tables.md)의 `select`를 쓴다. 한 자료는 일반 목록, 다른 자료는 교차표로 지정해도 된다.

예를 들어 다음 자료는 첫 행에 월 이름, 첫 열에 품목, 가운데에 수량이 있는 엑셀 범위를 뜻한다. 전체 계획의 `dimensions`는 `["품목","월"]`, `measure`는 `"주문 수량"`으로 둔다.

```json
{"id":"orders","origin":"orders","title":"주문표","period":"2026년","accessed":"2026-12-01","unit":"개","layout":"matrix","select":{"sheet":"주문","range":"C5:F8"}}
```

1. 왼쪽 위 칸은 첫 번째 차원 이름과 같아야 한다. 머리글은 한 줄이며, 행·열 이름은 각각 비어 있지 않고 중복이 없어야 한다. 병합, 숨김, 중복 항목은 자동으로 보완하지 않는다.
2. 교차표는 별도의 `keys`나 `value`를 받지 않는다. 각 칸의 행 이름과 열 이름을 키로 사용한다. 첫 번째 차원과 두 번째 차원, 측정 이름은 서로 다르게 정한다.
3. 기본 모드는 수치다. 문자로 된 식별자·상태라면 최상위에 `"value_kind":"text"`를 지정한다. 엑셀의 행 이름은 문자여야 한다. 문자 모드의 본문 숫자 셀을 표시 형식만 보고 문자로 바꾸지 않는다.
4. 한 자료는 최대 4,096칸, 보고서는 최대 2,000개 항목이다. 엑셀에서는 원래 셀 주소, 나머지는 표의 원래 행과 열을 남긴다. 그림은 본문 첫 칸을 1행 1열로 센다.

## 기호 배치와 머리글 초안 만들기

Windows 한국어 OCR이 있으면 모든 칸의 경계와 명칭을 입력하는 대신 본문 한 곳, 머리글 띠 두 곳, 표 크기와 범례 위치를 지정한다. `examples/status-geometry.json`에는 실제 문구와 칸별 경계가 들어 있지 않다.

```powershell
node jarvis.mjs --ocr tables map examples/markers.png examples/status-geometry.json --values --draft draft.json
```

1. `body`는 가로세로 머리글을 제외한 기호 표다. `shape`는 확인한 행·열 개수다. `row_band`의 위·높이와 `column_band`의 왼쪽·너비는 본문과 각각 같아야 한다. `legend`에는 기호의 `sample`과 글자의 `box`만 담는다. 모든 좌표는 원본 기준이다.
2. 모든 기호를 먼저 세고 가로·세로 위치를 검산한다. 한 칸에 하나씩 있어야 하고 경계가 분명해야 한다. 빈칸, 겹친 기호 또는 불규칙한 줄바꿈을 없는 행으로 처리하지 않는다. 가림과 입력 범위가 겹치면 중단한다.
3. 각 머리글과 범례를 지정한 영역 안에서 세 번 읽는다. `review`에는 일부만 읽힌 `partial`, 후보가 달랐던 `conflict`, 두 번 이상 같은 문구를 얻지 못한 `no_agreement`의 위치가 표시된다. `--values`가 있을 때만 문구를 응답에 담는다. `--draft`는 인식한 문구와 좌표, 원본 검증값을 **새 JSON 파일**에 저장한다.
4. 두 번 이상 같은 문구를 얻지 못한 곳이 있으면 `unresolved`로 끝난다. 이때 `--draft`를 요청했다면 파일을 쓰지 않고 종료 코드 2를 반환한다. 기기 상태나 글꼴에 따라 결과가 달라진다. `draft`는 확인이 끝났다는 뜻이 아니다. 원본에서 글자와 위치를 비교하고, 특히 `review`의 항목을 살펴본다.

원본과 초안을 확인했다면 다음과 같이 사용한다.

```powershell
$files = @('--source','panel','examples/markers.png','--source','log','examples/status-log.csv','--mapping','panel','draft.json')
node jarvis.mjs --ocr tables compare examples/status-mapped.json @files
node jarvis.mjs --ocr tables report examples/status-mapped.json result-mapped @files
node jarvis.mjs --ocr tables verify examples/status-mapped.json result-mapped @files
```

`--mapping`은 비교 계획의 `"select":{"mapping":"external"}`인 교차표와 정확히 연결한다. 파일명은 명령 인수로만 받는다. 표를 대조할 때 원본 파일의 검증값과 머리글·범례를 다시 읽으며, 문구가 달라지면 대조를 보류한다. 검증값이 바뀐 새 그림에 예전 초안을 재사용하지 않는다.

## 기호가 있는 이미지

색상과 크기가 일정한 무손실 상태표를 우선 사용한다. 일반 이미지 OCR이나 빈칸 추정으로 상태를 결정하지 않는다. 그림은 문자 모드에서만 대조한다. 다음은 `select`의 각 필드다.

| 필드 | 입력할 정보 |
|---|---|
| `source_sha256` | 확인한 이미지 파일의 SHA-256 소문자 64자리. 파일이 바뀌면 처음부터 확인한다. |
| `x`, `y` | 기호 표의 세로·가로 경계 좌표 목록. 이미지 원본의 픽셀 단위다. |
| `rows`, `columns` | 각 행과 열 순서에 맞춘 머리글. 원문 `text`와 `box`를 명시한다. |
| `legend` | 의미가 확인된 각 기호의 `sample`, 명칭 `text`와 그 명칭의 `box`. 기호와 명칭은 본문 밖에 둔다. |
| `header_check` | `{"lang":"ko","scale":2}`이면 머리글과 범례를 지정한 확대율로 다시 읽어 대조한다. `"reviewed"`는 해당 파일을 직접 확인한 명칭만 사용한다. |
| `masks` | 필요할 때 가릴 상자를 지정한다. 머리글·범례·본문 칸이 가려지면 자동 판정을 중단한다. |

이미지 좌표는 방향을 적용한 원래 크기에서 `[왼쪽,위,너비,높이]`다. `Get-FileHash -Algorithm SHA256 -LiteralPath .\example.png`로 지정한 파일의 검증값을 확인할 수 있다.

배포 예제는 확인한 이미지의 문구를 고정한 `reviewed` 방식이다. 한국어 인식이 가능한 Windows에서 직접 읽으려면 예제의 사본에 `"header_check":{"lang":"ko","scale":2}`를 지정하고 `node jarvis.mjs --ocr tables ...`로 실행한다. 이때 검사하는 15곳이 하나라도 다르면 `IMAGE_HEADER_MISMATCH`로 중단한다. 실패를 없애려고 검사를 임의로 끄거나 값을 정답에 맞춰 고치지 않는다.

모든 기호는 범례와 같은 크기이고 모든 픽셀의 RGB 값이 일치해야 한다. 빈칸, 가림, 중복, 걸친 기호가 있으면 `REVIEW_MARKER_GRID`를 반환한다. [기호만 따로 읽기](visual.md)로 원래 위치를 다시 확인한다. 표시가 같다는 사실로 실제 작업의 수행 여부까지 확정하지 않는다.
