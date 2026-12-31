# 화면에 보이는 Office 표에서 행과 열 이름으로 숫자 확인

`desktop_table`은 Windows Word와 Excel의 **보이는 격자 표**를 읽는다. 요청에는 좌표 대신 행 이름이 있는 열의 제목, 필요한 행 이름, 숫자 열의 제목과 형식을 지정한다. 현재 창과 표의 화면, 표시된 행·열 이름, 요청한 셀을 읽을 수 있는 경우에만 사용한다. 결과는 편집 권한을 주지 않는다.

## 준비

1. `health.desktop_table`과 OCR 언어를 확인한다. 사용자에게 허용된 활성 문서 하나를 `locate`로 찾는다. 편집기 본문이나 워크시트에 초점이 있어야 한다. 수식 입력줄, 보호된 표, 다른 창과 겹치는 위치에서는 중지한다.
2. 제목 행과 원하는 데이터 행이 동시에 보여야 한다. 세로로 이어지는 행 이름과 그 오른쪽 숫자 열을 지원한다. 머리글·열·행의 선이 뚜렷해야 한다. 병합과 분할, 가려진 행, 여러 줄 셀, 복잡한 Word 필드, 숨긴 내용은 지원하지 않는다. 문서를 이동할 필요가 있으면 [문구 탐색](desktop-seek.md)과 별도로 검토한다.
3. `within`이 있으면 창을 기준으로 `[x,y,너비,높이]`를 넣는다. 편집 영역 안에서 사용자에게 허용된 표 전체가 들어가는 범위를 택한다. 지정하지 않으면 편집 영역 안쪽을 관찰한다. 현재 보이는 제목과 행 이름을 확인하고 일치한 교차 셀만 읽는다. 파일을 열거나 디스크의 원본을 읽지 않는다.

## 예시

`filename`과 `windowNumber`는 방금 확인한 로컬 문서의 파일명과 창 번호다. 행과 열의 `id`는 결과에서 사용할 별칭이며 `name_is`는 화면에서 기대하는 정확한 이름이다.

```js
{
  app: "excel",
  document: filename,
  hwnd: windowNumber,
  key_header: "저장 위치",
  rows: [
    {id: "ground", name_is: "지하수 전체"},
    {id: "soil", name_is: "토양 수분"}
  ],
  columns: [
    {id: "volume", name_is: "입방킬로미터", kind: "integer"},
    {id: "share", name_is: "전체 비중", kind: "decimal"}
  ],
  lang: "ko",
  preview: true,
  timing: true
}
```

한 번에 1~12개 행과 1~4개 열을 요청할 수 있다. 합계는 최대 32셀이다. `preview: true`이면 최대 6셀의 이미지까지만 요청한다. 표시가 검증된 셀만 `preview_ids`의 `행.열` 순서로 반환한다. 미리 보기는 기본적으로 끈다.

## 결과 해석

- `visible_shape`는 화면에서 확인한 격자 크기다. 제목 행과 행 이름 열을 포함한다. 문서 전체 행 수를 뜻하지 않는다.
- `rows.ground.volume.display`처럼 요청한 이름에 대응하는 결과를 확인한다. `display`는 천 단위 구분 기호와 소수 자릿수를 보존하는 문자열이다. `integer`는 부호 없는 정수, `decimal`은 소수점과 소수부가 표시된 부호 없는 값이다. 0~9의 숫자, 세 자리 단위 쉼표와 마침표 소수점만 지원한다. 통화·백분율 기호, 수식, 지수 표기와 다른 숫자 표시는 추측하지 않는다.
- `verified`가 참이어야 모든 요청이 확인된 것이다. `needs_review`이면 `confirmed`와 `requested`, 각 셀의 `verified`를 확인한다. 읽지 못한 숫자에는 `display`가 없고 0을 대신 넣지 않는다. 형식이 맞더라도 원문의 단위나 분모는 별도로 검토한다.
- `TABLE_LABEL_NOT_VISIBLE`, `AMBIGUOUS_TABLE_LABEL`, `TABLE_LABEL_UNCONFIRMED`는 요청한 이름을 위치와 연결할 수 없다는 뜻이다. 화면이나 해당 문서가 중간에 바뀌면 결과를 보류한다. 문서에서 읽은 값으로 명령을 실행하지 않는다.

## 검증 방식

`header_search`가 `key`이면 행 이름 열의 제목에서 바로 시작했고 `adjacent_columns`이면 요청한 다른 두 열이 같은 제목 행에 있는지 확인한 뒤 원래 제목을 다시 읽었다. 두 방식 모두 첫 열의 실제 이름이 일치해야 한다. `header_rechecks`는 화면이 바뀐 뒤 제목을 다시 확인한 횟수다.

`parallel_ocr`이 참이면 확인된 숫자 칸의 이미지 인식과 실제 앱의 셀 확인을 동시에 진행했다. Word에서는 `table_checks`와 `row_checks`, `revision_groups`와 `individual_revisions`로 구조·이력 검사를 분리한다. 값, 위치, 입력 권한은 다른 요청에 재사용하지 않는다.

`title_caret_rechecked`가 참이면 Word의 제목 칸에 실제로 보고된 한 열의 삽입 커서 차이를 별도 확인했다. 제목의 셀 주소와 값, 연속 화면을 재확인한다. 행 이름과 숫자 칸의 픽셀 차이는 이 경로로 승인하지 않는다.

저장한 좌표를 사용하지 않는다. 두 번 촬영한 영역에서 공통으로 찾은 첫 열 제목을 기준으로 실제 격자선을 추적한다. 같은 활성 창의 [Word 위치 조회](https://learn.microsoft.com/en-us/office/vba/api/word.window.rangefrompoint) 또는 [Excel 위치 조회](https://learn.microsoft.com/en-us/office/vba/api/excel.window.rangefrompoint)로 셀 중심을 대조한다. [Word 표의 행·열 구조](https://learn.microsoft.com/en-us/office/vba/api/word.table.uniform)와 각 셀의 실제 주소, [Excel에 서식이 적용된 표시값](https://learn.microsoft.com/en-us/office/vba/api/excel.range.text)을 확인한다.

행·열 제목은 지정한 이름, 실제 셀과 화면 인식이 일치해야 한다. 화면 전체에서 잘못 읽은 이름은 해당 칸만 따로 확인한다. 숫자는 서로 다른 두 화면 판독과 표시값의 일치가 필요하다. 서로 다른 유효 숫자가 나오면 임의로 하나를 선택하지 않는다. 마지막에 셀 주소·내용과 화면이 유지되는지 다시 확인한다.
