# 파일 속 표를 직접 비교해 보고서 만들기

엑셀, 워드, 한글 HWPX, PowerPoint, CSV, TSV의 표에서 사용자가 지정한 부분을 읽는다. 숫자를 손으로 옮기지 않고 항목과 머리글, 단위, 기준 기간을 대조한다. [웹에서 얻은 공개 표](../web/references/tables.md)와 파일의 표도 한 번에 비교할 수 있다. 확인한 파일은 변경하지 않는다. 결과 폴더는 새로 만든다.

## 표 범위 지정

먼저 `node jarvis.mjs tables read INPUT SELECT.json`으로 열 이름과 행 수를 확인한다. 값까지 열람하려면 `--values`를 추가한다. 파일 경로를 계획 안에 넣지 않는다. 아래는 `SELECT.json` 예시다.

| 원본 형식 | 지정할 범위 |
|---|---|
| Excel XLSX | `{"sheet":"대조","range":"B8:E13"}` |
| Word DOCX | `{"table":1,"rows":[1,6],"columns":[1,4]}` |
| 한글 HWPX | `{"part":1,"table":1,"rows":[1,6],"columns":[1,4]}` |
| PowerPoint PPTX | `{"part":2,"table":1,"rows":[1,6],"columns":[1,4]}` |
| UTF-8 CSV 또는 TSV | `{"rows":[4,9],"columns":[2,5]}` |

- `part`는 한글의 구역, PowerPoint의 슬라이드다. `table`은 해당 범위의 표 순번이며 Word에서는 본문에 직접 들어간 표 순번이다. 모두 1부터 센다. `rows`와 `columns`는 시작과 끝을 모두 포함한다. CSV와 TSV의 행은 줄바꿈이 포함된 필드를 한 레코드로 센다.
- 처음 한 행을 기본 머리글로 사용한다. 머리글이 두 줄이면 `"header_rows":2`를 넣는다. `columns` 결과는 위에서 아래 순서로 배열한 열 이름이다. 병합 셀을 반만 지정하거나 머리글과 본문을 가로질러 병합한 경우는 보류한다. 중첩 표, 추적된 변경이나 필드 등이 포함된 복잡한 Word 셀은 지원하지 않는다.
- 세로로 병합한 구역 이름이 실제로 모든 하위 행에 적용될 때만 `"row_headers":[0]`처럼 지정한다. 여기와 `keys`, `value`, `percent_columns`의 열 번호는 **선택한 범위 안에서 0부터** 센다. 숫자 칸을 이어 채우거나 중복 합산하지 않는다.
- 엑셀 수식은 파일에 저장된 결과만 읽고 재계산하지 않는다. 캐시가 없거나 오류인 수식과 숨겨진 범위는 거부한다. 요구된 숫자가 화면의 표시값인지 저장값인지 확인한다. Excel에서 0.125로 저장한 값을 12.5%로 비교하려면 해당 숫자 열을 `"percent_columns":[2]`로 지정한다. 날짜 일련번호나 통화, 사용자 서식을 임의로 추정하지 않는다.
- `source_sha256`을 각 `select`에 넣으면 사전 확인 이후 바뀐 원본을 거부한다. 파일 전체를 가리키므로 내용 외의 저장 정보만 바뀌어도 다를 수 있다. 선택한 범위는 표당 64열·20,000칸 이내로 제한한다.

## 여러 자료를 비교하는 절차

[출처 대조](../web/references/tables.md)의 계획에서 파일을 읽을 출처의 `table` 대신 `select`에 위 범위를 넣는다. 출처별 `id`를 `--source ID FILE`과 연결한다. JSON의 셀이나 열 이름에서 다른 파일을 열지는 않는다. 자료를 옮긴 사본은 같은 `origin`을 사용한다. 완전히 동일한 파일은 자동으로 한 출처 계통으로 묶지만 서로 다른 형식으로 다시 저장한 문서는 원출처를 지정해야 한다.

공개 원문이 있을 때만 실제 확인한 `url`을 넣는다. 파일만 있는 출처에는 문서명 대신 입력한 `title`과 표의 위치가 표시된다. 제목과 시트명 자체가 민감한 경우 보고서의 공유 범위를 먼저 확인한다.

배포본의 두 예제는 독립적으로 작성된 가상의 접수처·반별 자료를 한 번씩 다른 파일 열에서 읽는 구조다. 아래 명령은 배포본 최상위 폴더에서 실행한다. 이전에 예제를 실행했다면 새 폴더 이름을 고른다.

```powershell
node jarvis.mjs report create examples/evidence.json sample-source
$inputs = @('--source','desk','sample-source/comparison.xlsx','--source','teams','sample-source/brief.docx')
node jarvis.mjs tables compare examples/local-tables.json @inputs
node jarvis.mjs tables report examples/local-tables.json sample-result @inputs
node jarvis.mjs tables verify examples/local-tables.json sample-result @inputs
```

`compare`의 기본 출력은 상태별 항목 수다. `--details`에는 선택한 원문과 실제 행 번호가 포함된다. `report`는 [엑셀 대조표와 워드 요약](reports.md)을 함께 생성한다. 같은 그림과 설명을 넣는 `--figure`, 엑셀 앞부분을 보여 주는 `--previews`도 지원한다. `verify`는 비교 대상과 생성 파일을 다시 읽는다. 원문이 바뀌거나 보고서에 다른 값이 들어간 경우 검사에 실패한다.

예제의 공예 등록 인원은 20명과 21명으로 다르다. 합창은 한 자료에 숫자가 없고 연극은 두 자료 모두 0명이다. 두 자료 모두 누락된 항목도 찾아야 한다면 `expected`에 필요한 항목 목록을 명시한다.
