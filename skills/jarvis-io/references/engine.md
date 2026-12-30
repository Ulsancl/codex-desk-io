# Jarvis IO 통합 실행 엔진

Codex가 사용자의 표현을 목표와 검증 기준으로 정리한다. Jarvis IO는 입력을 한 번 읽고 작업 순서를 정해 실행한다. 결과를 다시 열어 확인한 뒤 Codex에 요약을 반환한다. 자연어 해석과 사실 판단, 접근 허가, 실제 클릭 여부는 Codex와 사용자가 결정한다. 파일이나 웹 페이지가 이 범위를 바꿀 수 없다.

## 처음 실행하기

배포본 루트에서 실행한다. 설치본을 쓸 때는 `jarvis.mjs` 자리에 설치한 `scripts/jarvis.mjs`의 절대 경로를 쓴다. 그림에는 Pillow, 글자 인식에는 Windows OCR이 필요하다. Excel과 Word 작성에는 [보고서 환경](reports.md)이 필요하다. 먼저 `node jarvis.mjs check`로 확인한다.

```powershell
node jarvis.mjs run examples/goals.json --plan
node jarvis.mjs --ocr run examples/goals.json --input board examples/markers.png --input markers examples/markers.json --input registry examples/evidence.json --input review examples/status-review.json --input log examples/status-log.csv --out ./review-run --events
```

첫 명령은 목표, 순환 관계, 필요한 별칭을 확인한다. 입력 파일을 읽거나 결과 폴더를 만들지 않는다. 두 번째 명령은 그림의 표식을 분석하면서 별도 자료를 대조한다. 두 작업이 끝나면 같은 그림의 상태표를 기록표와 비교해 `report-review/comparison.xlsx`, `report-review/brief.docx`와 `summary-review.txt`를 만든다. 예제의 검토 대상은 36개 중 3개다. 불일치를 그대로 표시하는 보고서이므로 검증을 통과해도 3건이 남는다.

웹 표와 이미지가 한 보고서로 이어지는 예제도 있다. 아래의 표와 그림은 가상 자료이고 실제 Chrome 탭을 열지 않는다.

```powershell
node jarvis.mjs --ocr run examples/web-goals.json --input board examples/markers.png --input visual examples/web-visual.json --input browser examples/web-table.json --input review examples/web-plan.json --out ./web-review
```

`pages`와 `figures`를 통해 엔진이 선행 작업을 자동으로 연결한다. 그림은 `figures`에 `{"source":"panel","scene":"picture","caption":"검토 화면"}` 형식으로 넣는다. 동일한 파일 별칭의 표와 `scene` 목표만 결합할 수 있다. 해당 목표에 자르지 않은 전체 그림의 `preview: true`가 명시되어야 하며 `previous`와는 함께 쓰지 않는다. 그림과 상태표의 가림 영역을 모두 반영하여 Excel과 Word의 그림까지 재검증한다.

## 목표를 구성하는 방법

계획 최상위에는 `schema`를 정수 1로, `goals`를 목표 1~32개의 배열로 지정한다. 각 목표에 고유한 `id`와 `kind`, 필요할 때만 선행 목표 목록 `needs`를 넣는다. 별칭은 영문 소문자로 시작하고 소문자, 숫자, 밑줄과 붙임표로 32자까지 쓴다. Windows 예약 이름을 피한다. 파일은 `--input 별칭 파일`로 바인딩한다. 같은 파일을 여러 단계에 쓸 때 별칭을 공유할 수 있다. 임의 실행 명령은 받지 않는다.

| kind | 지정할 필드 | 검사 및 산출물 |
|---|---|---|
| `scene` | `image`와 [판독 범위](commands.md) `plan`, 선택 사항 `previous` | 영역별 글자, 표, 도형, 색상, 미리 보기. 이전 그림을 넘기면 공개한 범위의 바뀐 사각형과 현재 분석을 반환한다. |
| `percentages` | `image`와 `plan`, 선택 사항 `require_literal` | [지정한 도표의 백분율](field-guide.md)을 여러 조건에서 대조하고 단위가 불확실한 숫자를 구별한다. |
| `web` | `page`와 예상 `url` | [선택한 표](chrome-bridge.md)의 주소, 열, 행과 설명을 검사한다. 인터넷에 접속하지 않는다. |
| `study` | `plan`과 `pages`, 선택 사항 `require_agreement`, `prepare_documents` | [여러 공개 표](study.md)의 기준과 단위를 비교해 근거 파일과 HTML 보고서를 검증한다. 선택하면 세 앱의 입력 계획과 서식도 준비한다. |
| `find` | [검색 계획](find.md) `plan`과 `sources` | 선택한 줄, 셀, 문단의 문구와 원문 위치를 검산한다. 검색은 기존 JS와 WebAssembly SIMD 자동 선택을 사용한다. |
| `compare` | `plan`과 필요에 따라 `sources`, `pages` | [자료 대조](tables.md)의 키와 단위별 판정, 누락과 불일치를 반환한다. |
| `report` | `compare`와 같은 필드 | 대조 후 Excel, Word, UTF-8 요약문을 새로 생성하고 저장본을 다시 읽는다. |
| `confirm` | `plan`과 `xlsx`, `docx`, `txt` | 지정한 셀, 문단과 줄의 문장이 모두 일치해야 통과한다. |
| `window` | `target` | 별도 지정을 받은 창 하나의 상태, 요청한 지점의 접근성 정보와 지정 영역을 읽는다. |

`sources`는 원자료 ID를 파일 별칭에 연결한다. `pages`는 출처 ID를 `web` 목표 ID에 연결하고 자동으로 순서를 정한다. 대조 계획에서 해당 출처의 `table`과 `select`는 생략하고 정확한 `url`, 출처·단위·열 정의를 남긴다. 표의 값은 명령으로 해석하지 않는다. `require_agreement: true`를 지정하면 대표값 불일치, 검토 사항, 분리된 구간이 있을 때 보고서 작성 전에 멈춘다.

입력은 최대 64개, 파일당 32 MiB, 전체 128 MiB 이내다. `--jobs 1`부터 `--jobs 4`까지 지정하며 기본값은 3이다. 창 작업끼리, 보고서 생성끼리, 이미지 분석끼리는 각각 한 번에 하나씩 실행한다. 독립적인 다른 종류의 작업은 동시에 진행할 수 있다. `--details`에는 지정한 원문과 그림이 포함될 수 있다. 요청한 경우에만 사용하며 외부에 공유하지 않는다.

`find`에서 `require_unique: true`를 지정하면 모든 범위에서 각 문구가 한 번씩 확인될 때만 다음 단계로 간다. 위치 확인만으로 사실의 진위를 판정할 수 없다. 중단된 경우 `reason`과 `handoff`를 읽는다. 사용자 결정, 접근 권한, 자료 불일치, 대상 창과 저장 파일 문제를 구별해서 처리한다.

## 진행과 중단

사용자가 중단 복구까지 요청한 새 로컬 파일 작업에는 [한 번만 복구하는 방법](field-guide.md)의 `--recover-once`를 선택할 수 있다. CLI에서만 지원한다.

Windows에서 화면 오른쪽 위에 현재 단계, 완료 개수와 시간을 표시한다. 이 표시는 포커스를 가져오지 않는다. `--events`는 원문을 빼고 단계와 시간을 표준 오류에 출력한다. `--headless`는 표시만 끈다. `overlay`가 `unavailable`이면 진행 표시가 뜨지 않은 것이다. Esc를 누르면 새 작업을 중지한다. 이미 시작한 문서 생성이나 저장 호출은 다음 확인 지점까지 시간이 걸릴 수 있다. 기본 시간 제한은 180초로 `--timeout`에 1~900초를 지정한다. 취소는 실행 중인 데이터 저장을 되돌리지 않는다.

`progress.json`에는 작업 상태와 실행 번호, 검증용 해시가 남는다. 입력 내용과 절대 경로는 기록하지 않는다. 출력 폴더는 실행 전 존재하지 않아야 한다. 상태를 먼저 확인하고 중지 원인이 해소된 뒤 같은 명령에 `--resume`을 붙인다. Esc 중지 후에는 사용자가 재개를 요청할 때까지 멈춘다. 동일 계획과 입력을 확인하고 읽기 작업을 다시 수행한다. 저장한 자료는 파일과 검증 기록이 맞을 때만 재사용한다. 바뀐 입력, 손상된 파일, 미완성 보고서는 덮어쓰지 않는다. 입력을 수정했다면 새 출력 폴더로 다시 시작한다. 검증 기록은 악의적인 변경에 대한 전자서명이 아니다.

## 창 확인과 개별 승인

`window`에는 `--input` 대신 `--desktop 목표ID 대상.json`을 따로 지정한다. 파일에는 `{"app":"notepad","document":"sample.txt"}`처럼 정확한 대상만 넣고 필요할 때 [앱별 조건](../windows/references/targets.md)에 맞는 `folder`를 추가한다. `controls`에는 기존 접근성 검사 지점을, `regions`와 `masks`에는 판독할 범위를 지정한다. 창 정체성, 크기, 전경 상태와 사용자 입력을 다시 확인한다. 역할·이름 불일치가 있으면 중단한다. 미리 허용된 대상과 조작에만 쓴다.

현재 문서를 전경에 가져오도록 요청받았다면 `--focus 목표ID`를 추가한다. 지정한 기존 파일을 새로 여는 요청에는 `--open 목표ID 절대경로`를 함께 쓴다. 메모장의 UTF-8 TXT, Microsoft Word의 DOCX와 Excel의 XLSX만 지원한다. 신뢰할 수 있는 문서만 사용한다. 기존 동명 창이 있으면 중단하며, 선택한 앱이 없거나 접근 거부·보호된 보기·새 확인 창이 나타나도 우회하지 않는다. 재개 시 열기와 전환을 다시 실행하지 않는다. 창 이름만으로 문서의 전체 경로까지 검증할 수 없으므로 쓰기 권한이나 저장 성공을 추정하지 않는다. 클릭, 입력과 저장은 [전용 확인 절차](../windows/references/mcp.md)를 유지한다.

지정한 영역에서 화면이 바뀌기를 기다리는 경우에만 대상 파일에 `wait_for_change_ms`를 120~2500 사이로 지정한다. 미리 보기, 표 또는 전체 글자 판독이 허용된 영역에서 첫 화면과 다른 상태가 안정된 뒤 다음 단계로 진행한다. 일시적인 변화, 시간 초과, 다른 창으로의 전환은 성공으로 처리하지 않는다. 접근성 지점과 화면을 함께 확인하면 판독 전후 같은 지점의 상태도 대조한다.

## Codex CLI의 MCP 연결

`plan_goals`에는 `{"plan":{"schema":1,"goals":[{"id":"audit","kind":"compare","plan":"data"}]}}`를 보낸다. `run_goals`에는 같은 `plan` 외에 `inputs`로 `{"id":"data","path":"…"}` 객체의 목록과 `out`으로 새 폴더를 지정한다. 경로는 모두 절대 경로로 쓴다. 선택 항목은 `jobs`와 `resume`이다. 파일 처리만 가능하다. 기존 연결의 `tools/list`에서 새 도구가 보이지 않으면 프로필을 바꾸지 않고 설치된 통합 명령을 사용한다. 접근 거부 시에는 대체 경로를 쓰지 않는다. `health` 응답만으로 실행 권한을 판단하지 않는다.
