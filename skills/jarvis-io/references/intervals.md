# 수치와 함께 적혀 있는 범위 대조

표본별 대표값이 서로 같은지와 각 자료가 제시한 범위에 공통된 값이 있는지를 별도로 본다. 사용자가 허용한 표의 범위가 명확하고 두 끝점을 모두 포함하는 경우에만 쓴다. 임의의 오차 한도를 추가하거나 표시 자릿수만으로 반올림 범위를 추정하지 않는다.

## 실행 예제

```powershell
$files = @('--source','design','examples/intervals-design.csv','--source','spec','examples/intervals-spec.csv')
node jarvis.mjs tables compare examples/intervals.json @files --details
node jarvis.mjs tables report examples/intervals.json result-intervals @files --previews
node jarvis.mjs tables verify examples/intervals.json result-intervals @files
```

가상 패널 6개의 도면과 제작표를 사용한다. 첫 자료는 mm로 너비·최소·최대를 표시한다. 두 번째 자료에는 cm로 너비와 한쪽 허용차가 있다. 두 번째 자료의 너비와 허용차를 모두 10배 해 mm로 비교한다. 6개 가운데 수치 자체가 다른 3개와 수치가 같아도 구간을 확인할 수 없는 2개를 구분한다.

## 열 연결

계획 최상위에 `"interval_label":"허용 범위"`를 지정한다. 자료마다 기존 `value`는 대표값을 가리킨다. `interval`에는 다음 중 한 형식만 지정한다. 열 번호는 0부터 시작하며 머리글을 함께 대조한다.

```json
{"label":"허용 범위","lower":{"index":2,"path":["최소"]},"upper":{"index":3,"path":["최대"]}}
```

```json
{"label":"허용 범위","radius":{"index":2,"path":["양쪽 허용차"]}}
```

- `radius`는 대표값의 양쪽에 더하고 빼는 **음수가 아닌 한쪽 폭**이다. 예를 들어 10에 폭 2면 8에서 12까지다. 총폭이나 퍼센트 변동률을 대신 넣지 않는다.
- `lower`와 `upper`는 같은 단위여야 하며 대표값을 포함해야 한다. 형식이 틀리거나 순서가 반대여도 자동으로 바꾸지 않는다.
- 서로 다른 단위를 명시적으로 변환할 때는 기본 대조와 같은 `power`와 `conversion`을 사용한다. 백분율은 같은 백분율 눈금으로만 비교한다. 값이 없으면 0으로 바꾸지 않는다.
- 자료가 구간을 공개하지 않으면 그 자료의 `interval`을 생략한다. 비교 기준과 대상, 단위, 기간, 판본을 먼저 확인한다. 같은 원문에서 가져온 자료, 종류가 다른 범위, 겹친 열, 병합된 범위 셀은 독립된 두 자료의 범위로 확정하지 않는다.
- 표준 오차, 신뢰구간, 허용 범위, 관측 범위는 서로 다른 개념이다. 각각의 의미는 원문에서 따로 확인한다. 이 기능은 끝점의 산술 비교만 하며 통계적 유의성이나 같은 모집단 여부를 판단하지 않는다.

## 결과 읽기

`status`와 `counts`는 원래 수치 판정이다. `interval.status`와 `interval_counts`는 범위 비교다. 구간이 겹쳐도 수치가 다르면 `different`를 유지한다.

| 구간 판정 | 의미 |
|---|---|
| `overlap` | 모든 범위에 들어가는 공통 구간이 있다. |
| `touching` | 공통된 값이 하나뿐이다. |
| `separate` | 공통 값이 없다. 가장 큰 하한에서 가장 작은 상한을 뺀 차이를 `gap`으로 표시한다. |
| `invalid`, `unavailable` | 잘못된 표기·중복 또는 누락을 확인한다. |
| `incompatible`, `shared_origin` | 범위 기준이 다르거나 출처가 겹친다. |

`review`는 수치 확인 건수, `interval_review`는 범위 판정을 보류한 건수다. `review_either`는 둘 중 하나라도 확인이 필요한 항목의 개수이며 한 항목을 두 번 세지 않는다.

Excel의 수치 판정은 지원되는 행에서 재계산된다. 별도 구간 열은 보고서 작성 시 원본으로 계산한 값이다. 원본을 수정했다면 새 보고서를 만들어 다시 검사한다. Word 요약의 항목 수와 Excel 원문 시트의 실제 자료별 표기도 확인한다.
