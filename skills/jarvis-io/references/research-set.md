# 여러 공개 표를 새로 수집하고 결과 대조하기

여러 주소 중 한 곳이 늦게 열리거나 페이지마다 확인 기록을 남기고 싶다면 [페이지별 수집과 중단 판정](capture-groups.md)을 확인한다. 요청의 `by_page` 옵션으로 같은 주소의 표만 묶는다.

[출처 범위](source-coverage.md)는 `coverage`에서 확인한다. 주소 수와 근거 수는 다를 수 있다. `minimum_sources`를 지정하면 비교 가능한 근거가 부족할 때 보고서 작성 전에 멈춘다.

사이트와 표 번호가 정해진 조사에 사용한다. 공개 주소의 실제 표를 읽어 단위와 기준을 맞추고 원문 좌표를 남긴다. 임의의 검색 결과를 알아서 열거나 출처의 독립성을 자동 판정하지 않는다. 의뢰받은 사이트와 항목의 의미를 먼저 확인한다.

## 준비와 실행

머리글과 데이터의 방향이 아직 확실하지 않으면 [목록부터 확인하는 조사](catalog.md)를 사용한다. `catalog`와 `study` 중 하나를 정한다. `catalog`는 실제 원표를 읽어 구조를 확인한 후 질문을 작성하고, `study`는 검토한 질문을 수집 직후에 실행한다.

[예시 요청 파일](https://github.com/Ulsancl/jarvis-io/blob/v24.0.0/examples/research-request.json)은 가상 자료다. 예제는 `plan`만 실행한다. 실제 조사 시 사용자가 요청한 공개 주소에 맞게 별도 파일을 작성한다. `study`는 [여러 표 대조 계획](study.md)이고 `sources`의 모든 `accessed`는 `"capture"`로 설정한다. 확인한 시각의 현지 날짜가 결과물에 들어간다. `tables`는 출처 ID별로 머리글이 있는 표 번호를 1부터 30 사이에서 지정한다. 자료를 이미 검토했다면 `heading`과 표의 `sha256`으로 범위를 더 좁힐 수 있다.

- 요청당 사이트 최대 8개, 표 최대 12개다. URL과 표 번호가 같은 중복 항목을 거절한다. 같은 URL의 여러 표는 한 묶음 안에서 수집한다. `max_tables`는 한 번에 읽을 표의 수로 1~3개이며 기본값은 3이다. 여러 표를 같은 페이지에서 대조할 때는 같은 문서 여부를 확인하는 v20 이상 확장을 사용한다.
- `window_minutes`는 첫 묶음을 열기 전부터 마지막 묶음 수집까지 허용할 시간 차이다. 1~90분이고 기본은 15분이다. 자료의 발표 연도나 측정 시점은 따로 확인한다.
- `require_agreement`가 참이면 불일치나 확인할 값이 있을 때 문서 준비 전에 정지한다. `prepare_documents`가 참이면 입력할 값과 서식까지 준비한다. 이 명령은 Office나 메모장을 열지 않는다.

```powershell
node jarvis.mjs research plan examples/research-request.json --out example-review
```

실제 주소를 넣은 요청 파일을 검토하고 새 결과 폴더를 선택한다. 출처별 표 번호, 자료의 기준과 접근 가능한 사이트를 확인한 뒤 수집한다.

```powershell
$study = @('my-research.json','--out','my-research-results')
$review = node jarvis.mjs research plan @study | ConvertFrom-Json
$review | Select-Object sites, sources, groups, prepare_documents, reviewed
```

```powershell
node jarvis.mjs research collect @study --reviewed $review.reviewed
node jarvis.mjs research verify @study
```

MCP에서는 `research_set`의 `mode`를 `plan`, `collect`, `verify` 순서로 사용한다. `request`와 `out`은 절대 경로다. `collect`와 `resume`에는 검토한 `reviewed` 값을 추가한다. 검증값은 파일과 출력 위치에 연결된다. 브라우저 접근 권한은 [Chrome 자동 연결](automatic-chrome.md)의 승인 범위를 따른다. 여러 사이트를 요청하면 실제 확장이 해당 사이트의 접근을 모두 확인해야 첫 수집을 시작한다. 연결이나 권한이 불확실하면 중단하고 안내한다. 다른 연결 수단으로 대신하지 않는다.

## 중단과 결과 확인

각 묶음이 완전히 검증된 후 `tables-01`처럼 번호를 붙여 원표와 `capture.json`을 함께 보관한다. 실행 당시 주소, 표 번호, 행·열 개수, 수집 시간, 파일과 표의 검증값을 확인한다. 원문은 `page-1.json` 등으로 저장한다. 공개 자료라도 사용자 요청 없이 수집본을 외부에 전송하지 않는다.

사용자가 기존 조사에서 이어서 작업하기를 원하고 중단 이유를 검토했다면 동일한 바인딩으로 `resume`을 실행한다. 보존된 묶음을 모두 확인한 후 허용된 시간 안에서 빠진 묶음만 수집한다. `PENDING_CAPTURE_REVIEW`, `CAPTURE_CHANGED`, `CAPTURE_WINDOW_EXPIRED`가 반환되면 기존 자료를 보존하고 새로운 조사가 필요한지 판단한다. 권한 거절과 사용자 취소를 자동 재시도하지 않는다. `verify`는 브라우저 연결 없이 로컬 자료를 다시 판정하며 누락된 결과를 만들지 않는다.

결과의 `collected`와 `reused`는 이번 실행에서 확인한 새 표와 기존 표를 구분한다. `sites`는 서로 다른 HTTPS 출처 주소의 수다. 같은 기관의 다른 사이트나 재게시된 자료가 독립된 연구를 뜻하지는 않는다. `study-research/report.html`과 `evidence.json`을 먼저 확인한다. 문서 저장도 의뢰받았다면 `study-research`를 입력 폴더로 두고 [문서 묶음](document-set.md)을 검토한 뒤 승인한 앱만 실행한다.
