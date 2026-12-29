# 표의 행마다 문서 사본 만들기

하나의 양식에 품목명이나 날짜를 반복해서 채우는 작업에 쓴다. 가령 두 품목의 안내문을 만들면, 표의 한 행이 문서 한 개가 된다. 입력한 파일은 수정하지 않는다. 사본 작성과 외부 발송은 별개의 작업이다. 이 기능은 발송하지 않는다.

## 배포본의 가상 예제

작업 폴더에서 새 파일명을 고른 뒤 다음 명령을 실행한다. Word 양식과 엑셀 자료를 생성하는 처음 두 명령은 예제 전용이다. 이미 양식과 표가 있는 사용자는 해당 자료에 맞게 아래의 연결 계획을 만든다.

```powershell
node jarvis.mjs word create examples/fill-template.json template.docx
node jarvis.mjs sheet create examples/sheet.json items.xlsx
node jarvis.mjs fill check template.docx items.xlsx examples/fill.json
node jarvis.mjs fill create template.docx items.xlsx examples/fill.json individual
node jarvis.mjs fill verify template.docx items.xlsx examples/fill.json individual
```

검증한 두 사본에 각각 인쇄물과 이름표가 들어간다. 품목은 본문과 표에 한 번씩, 수량과 금액은 해당 셀에 한 번씩 표시된다. 사용자가 양식을 따로 제공한 경우에는 그 파일의 내용과 서식을 기준으로 작업한다.

## 연결 계획

1. 양식은 DOCX, HWPX, PPTX 중 하나다. 일반 문단이나 표 셀에 `{{품목}}`처럼 교체할 위치가 있어야 한다. 원본을 고치지 말고 필요한 경우 사용자가 요청한 범위에서 [새 양식 사본](office.md)을 먼저 만든다.
2. `select`로 [원자료의 정확한 표](tables.md)를 지정한다. `key`는 중복이 없고 값이 비어 있지 않은 기준 열이다. `index`는 선택한 영역 안에서 0부터 센다. `path`는 상위 머리글부터 실제 열 이름까지의 목록이다.
3. 원하는 행만 고르려면 `keys`에 해당 기준값을 문자열 배열로 넣는다. 순번은 그 배열의 순서를 따른다. 생략하면 선택한 표의 모든 본문 행이 대상이다. 파일명과 출력 경로는 표의 값으로 정하지 않는다.
4. 각 `fields` 항목에 양식의 `part`, `paragraph`, `token`과 원자료의 `from`을 지정한다. 표 셀에서는 `table`, `row`, `column`도 함께 쓴다. 양식 안의 위치는 1부터 센다. 같은 표시가 여러 문단에 있다면 각 위치를 따로 지정한다. 한 문단의 같은 표시가 여러 번 나타나면 중단한다.

```json
{
  "select":{"sheet":"준비물","range":"B5:D7"},
  "key":{"index":0,"path":["구분"]},
  "keys":["이름표"],
  "fields":[
    {"part":1,"paragraph":2,"token":"{{품목}}","from":{"index":0,"path":["구분"]}},
    {"part":1,"table":1,"row":2,"column":1,"paragraph":1,"token":"{{품목}}","from":{"index":0,"path":["구분"]}},
    {"part":1,"table":1,"row":2,"column":2,"paragraph":1,"token":"{{수량}}","from":{"index":1,"path":["수량"]},"suffix":"개"},
    {"part":1,"table":1,"row":2,"column":3,"paragraph":1,"token":"{{금액}}","from":{"index":2,"path":["예상 금액"]},"format":"integer","suffix":"원"}
  ]
}
```

- 기본 `plain`은 제공된 문자 표기를 사용한다. `integer`는 정수에 세 자리 구분을 붙이고 `ko_date`는 ISO 날짜를 한국어 날짜로 쓴다. `prefix`와 `suffix`는 앞뒤에 붙일 글자다. 앞자리 0이 필요한 코드는 문자 그대로 사용한다.
- 빈 값은 `if_empty`로 명시한 경우에만 대체한다. 값이 0인 경우는 빈 값이 아니다. 병합으로 생긴 빈 위치, 중복된 행 키, 중첩된 교체 표시, 미완성 문구, 추적된 변경이나 보호 문서 등은 중단한다.
- `check`는 결과 폴더를 만들지 않고 모든 사본을 내부에서 검사한다. 이후 자료 변경에 대비하려면 계획에 `template_sha256`와 `select.source_sha256`을 넣어 확인한 파일에 고정한다.
- `create`는 최대 128개 문서를 `copy-001.docx`처럼 순번으로 저장한다. 마지막 파일까지 검사하고 나서 `copies.json`에 사본별 해시, 사용한 원래 행 번호와 개수만 남긴다. 출력 도중 중단되면 일부 사본이 남을 수 있다. 완료 기록이 없거나 `verify`가 실패하면 전달하지 않는다.
- 사본 내용에는 양식의 다른 본문과 문서 속성도 유지될 수 있다. 검증은 문단·값과 파일 내용에 대한 검사다. 인쇄 또는 공유 전에 실물 배치, 줄바꿈, 노트, 수신 대상을 따로 확인한다. 서명된 문서, 민감 정보 비식별화나 원문 삭제에는 적합하지 않다.
