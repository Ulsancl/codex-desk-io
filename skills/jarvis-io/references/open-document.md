# OpenDocument 저장본 판독

사용자가 허용한 로컬 ODS·ODT·ODP 파일에서 특정 범위를 확인한다. 앱이나 변환기를 열지 않고 저장된 문단과 표를 읽는다. 파일 형식 지원과 LibreOffice 등 개별 앱의 창 조작은 별도다.

## 자료별 선택

| 자료 | 읽기 | 선택 파일의 예 |
|---|---|---|
| ODS 스프레드시트 | `tables read` | `{"sheet":"준비","range":"B3:D6"}` |
| ODT 문서 | `office` | `{"parts":[{"number":1,"outline":true,"text":[1,2]}]}` |
| ODT 표 | `tables read` | `{"table":1,"rows":[1,4],"columns":[1,3]}` |
| ODP 슬라이드 | `office` | `{"parts":[{"number":1,"outline":true,"find":["학용품"]}]}` |
| ODP 표 | `tables read` | `{"part":1,"table":1,"rows":[1,4],"columns":[1,3]}` |

```powershell
node jarvis.mjs tables read sample.ods sheet.json --values
node jarvis.mjs office sample.odt body.json
node jarvis.mjs office sample.odp slide.json
```

- ODT 본문 전체가 한 단위다. `number:1`은 1쪽을 의미하지 않는다. ODP는 실제 슬라이드 번호를 쓴다. 발표자 노트, 주석, 숨긴 슬라이드와 바깥 주소의 이미지를 열지 않는다. 저장 패키지 안 `Pictures`에 있는 그림은 [포함 그림 판독](office.md) 범위를 따른다.
- [원문 검색](find.md)의 `parts`에 ODT는 `[1]`, ODP는 필요한 슬라이드 번호를 넣는다. ODS의 `select`는 시트와 셀 범위를 받는다. [표 대조](tables.md)와 [교차표](matrix.md)에서도 같은 선택 방법을 사용한다.
- ODS는 표시값과 저장값이 다를 수 있다. 숫자는 원래 십진수, 날짜·시간은 저장 문자열을 사용한다. 수식은 계산하지 않고 저장된 결과만 사용한다. 계산 결과가 없으면 확인을 요구한다. 새로 수정한 파일이라면 먼저 실제 편집기에서 계산과 저장을 확인한다.
- 퍼센트 열은 0부터 세어 `"percent_columns":[2]`처럼 명시한다. 통화 값은 `"currency":"KRW"`처럼 파일과 같은 코드를 명시한다. 대조 계획의 자료 단위 `unit`도 맞춰야 한다. 표시는 원화인데 코드가 다르면 임의로 바꾸지 않는다.
- 반복 행과 열은 선택한 사각형의 교집합만 처리한다. 병합이 잘리거나 숨긴 행·열, 배열 수식, 모호한 셀 또는 지원하지 않는 필드가 포함되면 범위를 다시 확인한다. 복잡한 문서 구성과 모든 스타일·폰트·그림 배치가 화면과 같다고 간주하지 않는다.
- 암호화한 패키지와 스크립트가 포함된 지원 밖 자료는 열지 않는다. ODF를 직접 덮어쓰거나 ODT·ODP 양식 편집을 시도하지 않는다.

[OASIS OpenDocument 스키마](https://docs.oasis-open.org/office/OpenDocument/v1.3/os/part3-schema/OpenDocument-v1.3-os-part3-schema.html)
