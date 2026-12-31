# Jarvis IO · 자비스 아이오

**`$jarvis-io`로 Windows 앱의 화면을 읽고 조작하세요.** Codex가 사용자의 목표와 화면에 맞춰 다음 행동을 고릅니다. Jarvis IO는 대상과 현재 상태를 확인한 뒤 입력하고 실제로 바뀐 화면을 돌려줍니다. 웹 자료 분석, 문서 작성과 저장 검증도 지원합니다.

[최신 릴리스](https://github.com/Ulsancl/jarvis-io/releases/latest) · [Windows](skills/jarvis-io/windows/GUIDE.md) · [웹](skills/jarvis-io/web/GUIDE.md) · [파일](skills/jarvis-io/SKILL.md) · [성능 측정](bench/README.md)

![시험 문서에 표시한 Jarvis IO 작업 상태와 클릭 링](examples/indicator.png)

## 시작하기

**v65.2는 그래프 숫자 앞의 ±와 부호가 엇갈린 판독을 구별합니다.** 같은 이미지 6장의 숫자 31개를 확인한 결과 30개는 일치했고 1개는 검토 대상으로 남았습니다. [추가 숫자 판독 시험](bench/web-v65.md#부호-대조를-포함한-v652)에 v64부터의 결과와 추가로 걸린 시간을 기록했습니다. 확장 23.1.0에 별도 변경은 없습니다.

**v65.1은 선택한 그림을 두 장씩 동시에 읽습니다.** 이전과 같은 네 그림에서 문자 판독 시간의 중앙값은 0.819초에서 0.520초로 줄었습니다. [두 방식의 시간과 정확도](bench/web-v65.md#그림을-두-장씩-읽는-v651)를 함께 확인하세요. 이미 선택형 확장 23.1.0을 적용했다면 이 보완만을 위한 Chrome 변경은 없습니다.

**v65는 한 임시 탭에서 최대 12단계의 조작을 이어갑니다.** 공개 사이트에서 보이는 이름과 섹션을 확인하고, 탭과 펼침 영역을 조작하거나 빈 양식에 시험값을 넣어 확인합니다. 병합 표는 셀과 병합 범위를 보존하고, 선택한 그림은 로컬에서 문자를 판독할 수 있습니다. [동작과 확인 방법](skills/jarvis-io/references/web-flow.md)과 [v64 비교 기록](bench/web-v65.md)을 확인하세요.

**v64는 Chrome에서 검색하고, 펼침 버튼과 탭을 조작하고, 실제 그림과 표를 읽습니다.** [동작 범위와 로그인 인계](skills/jarvis-io/references/web-interaction.md)에서 확장 22.0.0과 사용자 인증 절차를 확인하세요. [실제 비교 기록](bench/web-v64.md)에 검색부터 Excel·Word 저장까지 측정한 시간, 성공한 작업과 보류한 항목을 구분했습니다.

**v63은 [선택형 Chrome 확장 21](skills/jarvis-io/references/https-access.md)에서 새 HTTPS 도메인의 공개 자료를 읽습니다.** 사용자가 Chrome에서 추가 권한을 한 번 허용하면 사이트를 매번 등록할 필요가 없습니다. 표가 없는 페이지의 문단, 제목, 그림 설명과 링크도 확인합니다. 이 권한은 로그인한 사이트까지 포함할 수 있어 기본으로 부여하지 않습니다. [검증 기록과 한계](bench/https-v63.md)를 확인하세요.

**v62는 [목록에 없는 앱에서 보이는 도구와 그림](skills/jarvis-io/windows/references/desktop-scene.md)을 Codex에 전달합니다.** 승인된 전경 창에서 체크박스, 라디오 항목, 탭, 버튼과 비어 있는 단일 입력란을 다룹니다. [실제 시험](bench/scene-v62.md)에서 모델이 차트 네 장을 보고 증가폭이 가장 큰 항목을 모두 골랐습니다. 시험 앱은 세 종류의 전용 Windows 창이었습니다.

**v61은 [지정한 Word·Excel 파일을 직접 열고 이미 열린 창을 확인](skills/jarvis-io/windows/references/desktop-target.md)합니다.** 두 앱 열기와 표 판독, 탭 왕복, 새 연결에서의 검증, 시험 사본 종료까지 마친 세 번의 중앙값은 [16.291초](bench/target-v61.md)였습니다.

**v60은 표의 숫자를 읽는 동안 실제 Office 셀을 대조합니다.** [같은 문서를 각 세 번씩 번갈아 확인](bench/table-v60.md)한 결과 Word 30셀 조회가 5.325초에서 1.661초로 줄었습니다. Excel은 연결을 포함한 시간이 거의 같았습니다.

| 하려는 일 | 첫 단계 |
|---|---|
| 같은 페이지에서 여러 단계 조작, 양식 작성, 병합 표와 이미지 문자 판독 | [확장 23.1을 사용한 단계별 검증](skills/jarvis-io/references/web-flow.md) |
| 공개 검색, 버튼 조작, 그림 판독, 로그인 인계 | [웹 조작 안내](skills/jarvis-io/references/web-interaction.md) · `chrome_explore`와 `chrome_login` |
| 새 도메인의 공개 웹페이지나 표 읽기 | [선택 권한과 본문 판독](skills/jarvis-io/references/https-access.md) · `chrome_pages`, `chrome_access`, `chrome_tables` |
| 처음 보는 앱에서 화면에 따라 다음 동작 선택 | [Codex가 화면을 보고 한 단계씩 조작](skills/jarvis-io/windows/references/desktop-scene.md) · `desktop_scene`, `desktop_step` |
| 창 확인부터 실제 동작 검증까지 | [컴퓨터 제어 순서](skills/jarvis-io/windows/references/control-engine.md) |
| 지정한 로컬 Word·Excel 파일 열기나 창 전환 | [문서 열기와 전환](skills/jarvis-io/windows/references/desktop-target.md) · `desktop_target`, `desktop_acquire` |
| 화면 밖의 문구 찾아가기 | [문구와 이동 확인](skills/jarvis-io/windows/references/desktop-seek.md) · `desktop_seek` |
| 표에서 행 이름과 열 제목으로 숫자 대조 | [보이는 Office 표 읽기](skills/jarvis-io/windows/references/desktop-table.md) · `desktop_table` |
| 탭 또는 버튼 이름부터 찾기 | [도구 영역 탐색](skills/jarvis-io/windows/references/control-map.md) · `desktop_scan` |
| 기존 Chrome 확장 업데이트 | [파일 교체와 복원](skills/jarvis-io/references/extension-update.md) · `chrome update`로 미리 보기 |
| 위치가 바뀐 탭이나 버튼 찾기 | [이름과 목표 상태 검토](skills/jarvis-io/windows/references/desktop-goal.md) · `desktop_plan`, `desktop_run` |
| Chrome에서 승인한 표 수집 | [사이트 권한과 자동 연결](skills/jarvis-io/references/automatic-chrome.md), [여러 표를 한 번에 조사](skills/jarvis-io/references/research-set.md) |
| 여러 페이지의 수집 상태 확인 | [페이지별 묶음](skills/jarvis-io/references/capture-groups.md) |
| 서로 독립적인 근거의 수 확인 | [반복 게시와 공통 분모](skills/jarvis-io/references/source-coverage.md) |
| 처음 본 표의 구조와 원문 확인 | [원표와 후속 질문](skills/jarvis-io/references/catalog.md) |
| 조사부터 저장본 검증까지 | [한 폴더에서 조사와 문서 작업](skills/jarvis-io/references/workflow.md) |
| 요청 제한이 짧은 경우 | [한 앱씩 이어서 작성](skills/jarvis-io/references/steps.md) · [세 앱 실측](bench/steps-v37.md) |
| 단위와 기준이 다른 자료 대조 | [공개 표 대조 예제](skills/jarvis-io/references/study.md) |
| 합계 검산과 중복 확인 | [합산할 항목을 원표에서 직접 선택](skills/jarvis-io/references/study-sum.md) |
| Excel, Word, 메모장에 입력하고 저장 | [여러 앱 연결](skills/jarvis-io/references/document-set.md) 또는 [한 앱의 여러 위치 입력](skills/jarvis-io/references/document-batch.md) |
| Word 문단과 표의 칸을 함께 채우기 | [표 입력 예시](examples/batch-word-table.json) |
| 복구 전후 PDF 및 Word 출력 대조 | [선택한 쪽의 글자와 픽셀 확인](skills/jarvis-io/references/print-comparison.md) |
| 여러 시트에서 같은 주소의 셀을 서로 다르게 채우기 | [시트별 계획 예시](examples/batch-sheets.json) |
| 저장된 수식이 맞는지 확인 | [Excel 함수 검산](skills/jarvis-io/references/excel-verification.md) · [실제 Excel 검증 결과](bench/excel-v38.md) |
| 앱이나 제어기가 끊긴 작업 검증 | [복구 실측과 제한](bench/README.md) |
| 파일에 저장됐지만 기록이 빠진 위치 확인 | [앱을 실행하지 않고 중단 지점 대조](skills/jarvis-io/references/progress.md) |
| 저장 직후 끊긴 편집창을 이어받기 | [인계 조건](skills/jarvis-io/references/editor-handoff.md) · [세 앱의 연속 장애 실측](bench/recovery-v34.md) |
| 제어기는 중단됐지만 편집창은 남은 경우 | [미저장 입력 보존](skills/jarvis-io/references/editor-handoff.md) |
| 설치된 파일과 실제 응답 구분, 옮긴 결과물 검증 | [상태 점검과 읽기 전용 검산](skills/jarvis-io/references/check-results.md) |
| 앱을 열고 입력하고 저장하는 데 걸린 시간 | [구간별 시간 확인](skills/jarvis-io/references/timing.md) |

<details>
<summary>이전 버전에 추가된 기능</summary>

**v28은 앱이 열려 있는 상태에서 실행 담당 프로세스가 끊겼을 때 미저장 입력을 확인해 이어 씁니다.** [이어 쓸 수 있는 조건](skills/jarvis-io/references/editor-handoff.md)과 [Chrome 수집 뒤 두 장애를 연이어 시험한 결과](bench/editor-v28.md)를 확인하세요.

**v27은 Excel의 여러 시트를 한 통합 문서에 저장합니다.** 같은 셀 주소를 시트별로 구분하고 이미 확인한 저장 위치에서 재개합니다. [시트 입력 계획](skills/jarvis-io/references/document-batch.md) · [시트 경계에서 강제 종료한 실측](bench/sheets-v27.md)

**v26에서는 경로나 이름이 바뀐 문서를 앱 없이 검산합니다.** [실제 연결 상태와 저장본 대조](skills/jarvis-io/references/check-results.md)에서 사용법을 확인하세요. [실측 결과](bench/review-v26.md)에는 파일 내용과 바이트 단위의 차이를 각각 확인한 기록이 있습니다.

**v25에서는 처음 보는 표부터 살펴보고, 같은 원문에 여러 질문을 할 수 있습니다.** 분모와 분자의 위치를 남기고 저장한 Excel의 공유 수식도 셀마다 검산합니다. [표를 읽은 뒤 질문하기](skills/jarvis-io/references/catalog.md) · [실제 앱에서 측정한 결과](bench/catalog-v25.md)

**v24는 Chrome에서 승인한 표를 수집하고 근거 자료와 문서 준비 결과를 함께 확인합니다.** [조사 범위와 사용법](skills/jarvis-io/references/research-set.md) · [새 수집부터 앱 저장까지의 실측](bench/research-v24.md)

**v23에서는 문서 사이에서 제어기가 끊겨도 한 번의 요청으로 이어갈 수 있습니다.** [문서별 실행 순서와 복구 조건](skills/jarvis-io/references/document-set.md)을 지정하면 이전 사본의 종료, 저장본, 다음 앱의 미실행 상태를 먼저 확인합니다. [Windows에서 확인한 시간과 중단 조건](bench/watch-v23.md)도 함께 살펴보세요.

**v22.1은 Word의 연속 문단을 함께 대조합니다.** 개별 서식이 없는 빈 문단만 묶어 채우고 저장 후 본문과 서식 이름을 다시 확인합니다. [실제 Word 교차 측정](bench/word-v22.1.md)에서 96문단 입력은 53.1%, 29문단은 26.7% 단축됐습니다.

**v22는 Excel·Word·메모장을 한 작업으로 묶습니다.** [사용할 앱과 순서를 지정](skills/jarvis-io/references/document-set.md)하면 진행 중인 앱과 완료 수를 표시합니다. 중간에 멈췄을 때는 이미 저장한 문서를 대조한 뒤 남은 작업을 이어갑니다. [세 앱 강제 종료와 제어기 중단 시험](bench/set-v22.md)

**v21은 여러 표에서 같은 항목을 찾아 단위와 비교 기준을 확인합니다.** [공개 표 대조 예제](skills/jarvis-io/references/study.md)로 항목 순서가 다르거나 가로·세로가 바뀐 표를 비교할 수 있습니다. [실제 Chrome과 세 앱 시험](bench/research-v21.md)에서 저장 전 앱이 각각 종료되어도 검증한 부분부터 이어서 작성했습니다.

**v20.1은 인접한 Excel 셀과 메모장 줄을 묶어 입력합니다.** [실측과 적용 범위](bench/bulk-v20.1.md)를 확인하세요. 설치 중 잠시 잠긴 파일은 바뀐 내용이 없는지 확인하며 제한된 횟수만 재시도합니다. `chrome status`는 브라우저를 열지 않고 등록 정보를 점검합니다.

**v20은 여러 셀·문단·줄을 실제 앱에 쓰고 검증한 저장 지점에서 작업을 재개합니다.** [여러 위치 입력과 앱 재실행](skills/jarvis-io/references/document-batch.md)에 따라 새 사본을 만들고 완성본을 확인하세요. [실제 앱 종료 시험](bench/field-v20.md)은 저장된 항목과 메모리에서 사라진 항목을 구분합니다. Chrome에서는 같은 주소의 표를 한 탭에서 함께 읽을 수 있습니다.

**v19에서는 한 번 승인한 Chrome 사이트의 공개 표를 자동으로 읽습니다.** [Chrome 연결 방법](skills/jarvis-io/references/automatic-chrome.md)에 따라 구성하면 요청할 때마다 아이콘을 누르거나 파일을 옮길 필요가 없습니다. [중복 입력 방지](skills/jarvis-io/references/entry-once.md)는 Excel 셀, Word 첫 문단, 메모장 첫 줄을 확인합니다. 입력 직후 처리 프로세스가 끊겨도 같은 내용이 확인되면 저장만 이어 갑니다. [실제 Chrome과 세 앱에서 측정한 결과](bench/field-v19.md)

**v18에서는 공개 도표의 백분율을 묶어 판독하고 파일 작업이 비정상 종료되면 한 번만 복구할 수 있습니다.** [Codex 기본 연결과 실행 예제](skills/jarvis-io/references/field-guide.md)에서 설정 미리 보기와 복구 조건을 확인하세요. [실제 자료와 Windows 앱으로 진행한 시험](bench/field-v18.md)은 데이터 수집, 도표 판독, 앱 저장과 접근 제한을 구분합니다.

**v17의 [통합 실행 엔진](skills/jarvis-io/references/engine.md)**은 [예제 목표](examples/goals.json) 하나로 그림 분석부터 스프레드시트, 보고서와 요약문 확인까지 진행합니다. `node jarvis.mjs run examples/goals.json --plan`으로 필요한 자료와 순서를 먼저 살펴보세요. Windows 진행 표시, 검증 후 재개, CLI MCP와 선택형 [Chrome 표 전달](skills/jarvis-io/references/chrome-bridge.md)을 지원합니다. 확장은 별도로 설치해야 하며 설치 도구는 Chrome 설정을 변경하지 않습니다.

**v16의 새 작업 흐름**은 [웹 원문에서 세 문서까지](skills/jarvis-io/references/research-workflow.md) 이어집니다. Chrome에서 필요한 행과 문장, 그림 위치를 찾고, Excel·Word·메모장에서 입력과 저장을 따로 검토합니다. `node jarvis.mjs confirm`으로 세 파일의 같은 문장을 한 번에 확인합니다. [개기일식 조사 실측과 접근 제한](bench/README.md)

</details>

### 설치와 확인

v24부터 새로 만드는 CLI 전용 연결은 긴 문서 작업을 위해 도구 호출당 360초를 사용합니다. 기존 20초 설정은 `cli-profile.mjs --check`에서 안내만 하며 덮어쓰지 않습니다. 기본 프로필과 접근 승인 설정은 변경하지 않습니다.

받은 ZIP의 SHA-256 값을 같은 릴리스의 `.sha256` 파일과 확인하고 압축을 풉니다. Node.js 20 이상에서 `install.mjs`가 있는 폴더를 엽니다.

```powershell
node install.mjs --dry-run
node install.mjs
node install.mjs --check
node jarvis.mjs check
```

`check`는 구성 파일과 실제 예제 처리 12건을 한 번에 점검하고 한국어로 안내합니다. 임시 폴더에 시험용 문서만 만들고 정리합니다. 환경에 없는 기능은 미실행으로 표시합니다. 사이트를 열거나 화면을 읽고 마우스·키보드를 보내지 않습니다. 앱 유형 등록, 실제 앱 설치와 사용자 승인 상태를 구분하세요.

새 대화에서는 `$jarvis-io 설치 상태를 확인하고 이 PC에서 쓸 수 있는 기능과 따로 확인할 부분을 알려 줘.`라고 요청해도 됩니다.

### 파일 작업과 연결 확인

**그림판에서 새 그림 그리기**는 이전 그림이나 이동 기록 없이 사용할 수 있습니다. [새 그림용 마우스 입력](skills/jarvis-io/windows/references/paint-live.md)은 확인한 빈 캔버스에서 시작해 실제 브러시·색상표·채우기를 사용합니다. 각 선의 중심 색상과 채워진 영역을 현재 화면에서 대조합니다. [강아지 세 장의 실측과 중간 중단 기록](bench/README.md)

**그림판에서 연속으로 그리기**는 [그림판 전용 안내](skills/jarvis-io/windows/references/paint-repeat.md)를 참고하세요. 매번 다음 선을 결정할 때 앞선 결과 화면을 활용합니다. 같은 그림을 다시 그려 달라는 요청에서는 검토한 입력과 각 단계의 기준 화면이 있을 때 중간 출력 비용을 줄입니다. [실제 소요 시간과 픽셀 대조](bench/README.md)

**마우스 드래그**는 그림판·Word·Excel·메모장·PowerPoint의 [지정한 영역](skills/jarvis-io/windows/references/drag.md) 안에서 한 번에 한 획을 입력합니다. 기본 제공 Computer Use 없이 독립 실행판과 CLI 서버에서 사용할 수 있습니다. 전용 시험 창에서 마우스 입력 24획을 확인했으며 각 앱의 도구와 입력 결과는 별도로 확인해야 합니다.

설치 후 Codex의 새 대화에서 `$jarvis-io`를 부르거나, 압축을 푼 폴더에서 `node jarvis.mjs help`로 [통합 명령](skills/jarvis-io/references/commands.md)을 확인하세요. 이 명령은 임의의 프로그램 실행이나 화면 입력을 지원하지 않습니다.

| 확인할 것 | 명령 | 의미 |
|---|---|---|
| 로컬 기능 종합 점검 | `node jarvis.mjs check` | 항목별 결과와 미실행 사유를 확인합니다. 자동 처리용 출력은 `check --json`입니다. |
| Windows 앱별 기능 | `node jarvis.mjs apps` | 지원하는 확장자와 동작, 추가 확인 조건을 봅니다. `apps excel`처럼 하나만 고를 수 있습니다. |
| 버전과 파일 구성 | `node jarvis.mjs doctor --quick` | 파일이 있는지 확인합니다. |
| 메모리 처리 | `node jarvis.mjs selftest --quick` | 파일을 만들지 않고 SIMD와 문구, 시계열, 이미지 변화 분석을 시험합니다. |
| 실행 환경 | `node jarvis.mjs doctor` | 엑셀, 워드, PDF 모듈과 OCR 언어를 불러봅니다. |
| 종합 동작 | `node jarvis.mjs selftest` | 예제 문서 작성·재판독, 이미지와 한국어 글자 인식, PDF와 서버 통신을 시험합니다. |
| 로컬 서버 응답 | `node jarvis.mjs health` | 새 로컬 서버와 초기 통신, 도구 목록과 상태를 확인하고 종료합니다. |
| 제어 권한과 실제 화면 | [CLI 프로필](skills/jarvis-io/windows/references/mcp.md) | 승인한 앱과 문서의 화면을 별도로 확인합니다. |

새 Codex 대화에서 `$jarvis-io`를 지정하세요. 기본 설치는 사용자 폴더의 `.codex/skills/jarvis-io` 한 곳에 파일을 복사합니다. `CODEX_HOME`을 지정했다면 그 아래에 설치합니다. 브라우저 확장, 상주 서비스, 계정 연결과 추가 패키지는 설치하지 않습니다.

| 요청 예시 | 하는 일 |
|---|---|
| `$jarvis-io 이 두 공개 원문의 마감일과 신청 조건을 비교하고 출처를 붙여 줘.` | 적용일·예외·중복 출처와 근거를 확인합니다. |
| `$jarvis-io 이 공개 자료의 조사 결과 절에서 그래프와 본문, 표를 대조해 줘.` | [제목별로 범위를 좁혀](skills/jarvis-io/web/references/sections.md) 그림 설명과 실제 화면, 본문의 근거를 연결합니다. |
| `$jarvis-io 지정한 탭의 그래프와 원표에서 최고치가 나온 달을 검증해 줘.` | 그림의 축과 범례를 읽고 표의 단위·키를 대조합니다. |
| `$jarvis-io Excel 보고서의 세 시트를 검산하고 Word에 요약해 줘.` | 필요한 범위를 한 번에 읽고 요약과 원자료를 비교합니다. |
| `$jarvis-io 독립 모드로 지금 선택한 연습.docx의 첫 문단을 확인해 줘.` | 지정한 전경 창 한 곳의 편집 화면을 확인합니다. |

### 범례로 상태표 읽어 보기

`node jarvis.mjs picture examples/markers.png examples/markers.json`으로 아래 연습용 그림을 읽어 보세요. 36칸 중 확인 21개, 수정 필요 8개, 대기 7개입니다. [기호 위치와 가린 칸을 다루는 방법](skills/jarvis-io/references/visual.md)

![여섯 문서의 여섯 단계에 서로 다른 검토 표시가 있는 연습 표](examples/markers.png)

그림과 [순서가 다른 기록표](examples/status-log.csv)를 연결하면 36칸 중 33칸이 일치합니다. 서로 다른 곳 2개와 기록이 빠진 곳 1개를 원본 위치와 함께 확인하세요. [엑셀 전체 대조표와 워드 요약을 만드는 방법](skills/jarvis-io/references/matrix.md)

기호가 반복되는 새 표에는 `tables map`을 사용해 보세요. [머리글과 범례 영역](examples/status-geometry.json)을 정하면 칸 경계와 머리글 초안을 만들고 판독이 달랐던 위치를 알려 줍니다.

```powershell
node jarvis.mjs tables compare examples/status-review.json --source panel examples/markers.png --source log examples/status-log.csv
```

### 안내문과 준비표에서 표기가 다른 곳 찾기

여러 문서에서 [같은 문구와 원본 위치](skills/jarvis-io/references/find.md)를 찾을 때는 `find` 한 번으로 묶어 보세요. 사본과 원출처를 표시하고 각 파일의 줄·문단·표 셀을 따로 돌려줍니다. 기본 출력에는 원문이 들어가지 않습니다.

`node jarvis.mjs tables compare examples/labels.json --source list examples/labels-list.csv --source sign examples/labels-sign.csv`를 실행하세요. `001`과 `1`, `HALL-A`와 `Hall-A`를 구분합니다. [엑셀과 워드로 대조 결과를 저장](skills/jarvis-io/references/tables.md)할 수도 있습니다.

두 그림의 차이는 `node jarvis.mjs diff before.png after.png examples/diff.json`으로 확인합니다. [원본 크기에 맞춘 범위와 가림 설정](skills/jarvis-io/references/diff.md)을 먼저 확인하세요. 미세한 색상 차이와 눈에 띄는 차이를 따로 집계합니다.

### 서로 다른 숫자와 허용 범위 대조

`node jarvis.mjs tables compare examples/intervals.json --source design examples/intervals-design.csv --source spec examples/intervals-spec.csv`를 실행해 보세요. [두 자료의 최소·최대와 허용차](skills/jarvis-io/references/intervals.md)를 같은 단위로 맞추고 대표값의 차이와 범위의 겹침을 따로 확인합니다.

한국어 글자가 화면 여러 곳에 있으면 [여러 영역 판독](skills/jarvis-io/references/visual.md)으로 묶어 보세요. 선택한 영역을 가린 뒤 최대 4개 인식기가 나눠 읽습니다. 원래 좌표와 입력 순서는 유지합니다. [한국어 표와 머리글 측정](bench/README.md)

한글로만 된 짧은 표 머리글과 이름은 `hangul_columns`와 `hangul_headers`로 [글자 모양까지 확인](skills/jarvis-io/references/visual.md)할 수 있습니다. 선명한 맑은 고딕 원본에서만 권장합니다. 판단할 수 없는 칸은 검토 대상으로 남습니다.

## 이전 버전에서 갱신

통합 이름은 **Jarvis IO(자비스 아이오)**입니다. 예전 이름은 기존 설치의 호출 경로를 유지할 때만 사용합니다.

`node install.mjs --dry-run --upgrade`로 대상을 살펴본 후 `node install.mjs --upgrade`를 실행하세요. `--check`의 종료 코드는 0이면 일치, 1이면 변경 필요, 2이면 오류입니다. 이전 파일은 먼저 백업합니다. 백업 폴더 이름은 설치 명령이 출력합니다.

- Desk IO 설치에서 인식한 `$desk-io`, `$win-io`, `$web-io`는 이전 이름으로 부를 때 사용할 호환 항목입니다. 기존 스크립트 경로를 유지하며 실제 구현은 같은 버전의 Jarvis IO에서 가져옵니다. 새 컴퓨터에서 예전 호출이 꼭 필요하면 `--compat`를 추가합니다.
- 사용자 작업물은 스킬 폴더 밖에 보관하세요. 변경을 되돌리려면 `node install.mjs --restore "출력된 백업 폴더"`를 사용하세요. 처음 설치에 `--dest`를 썼다면 같은 경로를 전달합니다. 설치 이후 직접 수정한 사본은 자동으로 덮어쓰지 않습니다.
- 이전 CLI 프로필의 개별 승인과 프로젝트 신뢰 기록은 유지합니다. `codex --profile desk-io`는 호환 경로이며 새 프로필은 별도로 만듭니다. 원래 컴퓨터의 구성이나 접근 권한을 다른 PC에 복사하지 마세요.

## 독립 Windows 모드

[앱별 지원표](skills/jarvis-io/windows/references/targets.md)에는 19개 유형이 있습니다. LibreOffice Writer·Calc·Impress·Draw와 Visual Studio Code는 실험 기능입니다. Visual Studio Code는 단일 문서에서 지정한 지점의 접근성 정보만 확인합니다. 실제 설치와 권한은 별도로 확인하세요.

입력 직전에도 화면 정보의 유효 시간을 검사합니다. 절전이나 시계 변경 후 이전 화면이 만료됐으면 다시 확인합니다. 이미 전송된 동작은 자동으로 반복하지 않습니다.

`click_guard`를 쓰면 승인받은 클릭을 [이름·종류·위치와 활성 상태가 일치하는 버튼](skills/jarvis-io/windows/references/mcp.md) 하나로 한정합니다. 전용 시험 창과 Windows 계산기에서 확인했습니다. 접근성 정보를 제공하지 않는 앱에서는 확인되지 않은 버튼으로 남을 수 있습니다.

Excel에서 `cell_guard`를 사용하면 [정확한 경로·시트·주소와 빈 셀 여부](skills/jarvis-io/windows/references/mcp.md)를 입력 전에 두 번 확인합니다. 기존 값, 수식, 보호·숨김·병합 또는 여러 칸이 선택된 상태에서는 입력하지 않습니다. 셀 확정과 파일 저장은 별도 단계입니다.

셀 입력을 확정할 때 `prepare_save:true`를 요청하면 선택 테두리가 멈췄는지 비교한 뒤 같은 파일의 저장 한 번만 준비합니다. 결과를 확인하고 저장을 명시적으로 요청해야 하며, 저장 결과는 파일을 다시 읽어 확인합니다.

Word·메모장의 `caret_guard`는 [선택한 글자가 없는지와 삽입 위치](skills/jarvis-io/windows/references/mcp.md)를 확인합니다. Word는 파일 전체 경로와 편집 보호 상태까지 확인합니다. 화면에 마지막 글자가 늦게 그려질 수 있어 예상 커서 위치와 연속된 장면을 함께 대조합니다.

창 처리가 느리면 `locate`, `observe`, `act` 요청에 `"timing":true`를 붙여 [화면 판독, 입력 전 대기와 전달 상태](skills/jarvis-io/windows/references/mcp.md)를 확인하세요. 호출 사이의 시간에는 모델 판단과 사용자 검토가 포함됩니다.

넓은 표에서 한 칸이 바뀌는 등 변화가 작으면 [변경된 부분 확대](skills/jarvis-io/windows/references/mcp.md) 옵션 `change_preview:true`를 사용할 수 있습니다. 처음 선택한 범위 안에서 변경된 부분과 주변만 보여 줍니다. 여러 곳이 넓게 바뀌면 원래 범위 전체를 다시 보여 줍니다.

진행 표시나 결과 영역이 변하고 있다면 후속 비교에 `wait_for_change_ms`를 지정할 수 있습니다. 허용된 전경 창의 같은 영역만 짧게 확인하고, 중간 화면을 계속 보내지 않습니다. 일시적으로만 바뀌거나 계속 움직이는 경우를 따로 표시합니다.

한글·한셀·한쇼·한워드·한PDF는 창 제목에 포함되는 파일명과 상위 폴더를 함께 확인합니다. 한국어 한컴오피스 2024에서 시험했습니다. [한컴 문서 선택 예시](skills/jarvis-io/windows/references/targets.md)에서 앱별 차이를 확인하세요. `.hwp`와 `.hwpx`는 열린 창과 로컬 저장본을 구분해서 읽습니다.

한글·한셀·한워드는 편집 영역만 골라 읽을 수 있습니다. 한글에서 이미 열린 HWPX 사본은 커서와 앞뒤 문구를 확인한 뒤 한 줄을 입력하고 저장할 수 있습니다. 저장 결과는 파일을 다시 읽어 확인합니다.

메모장·한글 HWPX·Word는 문서 처음과 끝, 줄의 처음과 끝, 방향키와 화면 단위 [본문 이동](skills/jarvis-io/windows/references/targets.md)을 지원합니다. 편집기와 삽입 위치를 확인한 뒤 요청한 동작을 한 번만 수행합니다. 이동 후 다시 본문을 확인합니다.

정확한 파일명으로 한 창을 선택하는 `locate`, 화면을 확인하는 `observe`, 한 동작을 처리하는 `act`를 제공합니다. [앱별 지원 범위](skills/jarvis-io/windows/references/targets.md)를 확인하세요. PowerPoint 슬라이드 선택과 그림판의 화면·포인터 확인은 실제 앱에서 시험했습니다. Notepad++ 및 Adobe Acrobat·SumatraPDF 규칙은 합성 창으로 검증했습니다. 앱의 읽기·클릭·텍스트·저장 권한은 서로 다릅니다.

사용자가 명시한 경우에만 사용합니다. 현재 PC에 Windows x64, Python 3.12 및 Pillow가 필요합니다. OCR을 쓰려면 해당 언어를 인식하는 Windows OCR과 선택 의존성이 필요합니다. 승인된 Python과 패키지 저장소를 사용하는 환경에서만 아래 명령으로 별도 환경을 준비하세요.

```powershell
$envPath = Join-Path $env:LOCALAPPDATA 'JarvisIO\python-ocr'
if (Test-Path -LiteralPath $envPath) { throw '기존 환경을 확인하세요.' }
python -m venv $envPath
$py = Join-Path $envPath 'Scripts\python.exe'
& $py -I -m pip install --only-binary=:all: -r skills/jarvis-io/windows/requirements-ocr.txt
node skills/jarvis-io/scripts/doctor.mjs
```

기존 설치에서 `DeskIO\python-ocr-v5`를 사용 중이면 그대로 사용할 수 있습니다. 필요한 경우 `JARVIS_IO_NATIVE_PYTHON`에 신뢰한 실행 파일의 절대 경로를 지정합니다.

### CLI 전용 연결

```powershell
node cli-profile.mjs
node cli-profile.mjs --install
node cli-profile.mjs --check
codex --profile jarvis-io mcp get jarvis_io
codex --profile jarvis-io
```

새 세션에서 “`jarvis_io`의 `health`로 연결만 확인해 줘”라고 요청하세요. 별도 `jarvis-io.config.toml`을 만들며 기본 설정을 변경하지 않습니다. 화면을 읽거나 입력할 때는 도구의 승인 절차가 적용됩니다. 사용하는 CLI에서 대화형 승인이 지원되어야 합니다. [MCP 요청 예시](skills/jarvis-io/windows/references/mcp.md)

### 조작 범위

전경 창 한 개의 최신 확인 정보로 한 번만 입력합니다. 키보드와 마우스를 사용하면 짧게 기다렸다가 문서와 포커스·선택 위치·화면을 다시 확인합니다. 조건이 바뀌었으면 진행 상황을 보존하고 새 화면을 검토합니다. 중단된 전송은 반복하지 않습니다.

**Esc**를 감지하면 자동 재개하지 않습니다. 이미 전달한 입력을 되돌리지는 못합니다. 직접 실행은 실행 중에, MCP는 작업 호출 및 다음 동작을 준비한 최대 45초 동안 Esc를 확인합니다. 전역 키보드 훅이나 입력 기록을 설치하지 않습니다. `python -I -B bench/v7-indicator.py --show`로 전용 시험 창에서만 상태 표시를 확인할 수 있습니다.

## 그림·화면을 한 번에 확인하기

[막대그래프와 꺾은선그래프 판독](skills/jarvis-io/references/visual.md)에서는 원본상의 축 눈금과 계열을 확인하고 위치에 따른 수치 범위를 계산합니다. 예제의 대출 건수는 가상의 값입니다.

엑셀 원본이 있다면 [차트의 참조 범위와 표시값 대조](skills/jarvis-io/references/chart.md)로 실제 참조 셀, 차트에 저장된 수치와 그림의 관찰값을 따로 비교하세요. 차트 자체의 저장값이 비어 있는 경우와 원래 셀이 0인 경우를 구분합니다.

```powershell
node jarvis.mjs picture examples/plot.png examples/plot.json
```

[표 그림과 엑셀의 같은 범위](skills/jarvis-io/references/visual.md)를 대조할 수 있습니다. `grid_check.py`는 글자와 수치를 저장된 셀에 연결하고, 읽기 어려운 칸과 값이 다른 칸의 주소를 돌려줍니다. 기본 결과에 원문을 싣지 않습니다. 엑셀 파일을 열거나 수식을 다시 계산하지 않습니다.

[영역별 판독](skills/jarvis-io/references/visual.md)은 원본 한 장에서 필요한 글자·수치·범례와 색을 확인합니다. 아래 예시는 개인 정보가 없는 [시험 그림](examples/indicator.png)에서 제목과 버튼을 판독하고 설명 한 줄을 가립니다. Pillow가 필요하며 한국어 글자 인식에는 Windows OCR을 사용합니다.

```powershell
python -I -B -X utf8 skills/jarvis-io/scripts/picture.py examples/indicator.png examples/regions.json --out-dir previews
```

## 웹 조사와 검산

연도와 단위가 같아도 대상 범위가 다를 수 있습니다. [NOAA 전 지구 해양 표면 자료](https://gml.noaa.gov/ccgg/trends/gl_data.html), [마우나로아 관측값](https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_annmean_mlo.txt), [WMO 공보](https://wmo.int/resources/publication-series/greenhouse-gas-bulletin/wmo-greenhouse-gas-bulletin-no-21)의 2024년 수치를 [판본과 범위를 지정한 예제](examples/observation-scopes.json)에서 비교해 보세요. `node jarvis.mjs evidence examples/observation-scopes.json`은 관측 범위가 달라 세 수치를 하나로 합치지 않습니다.

표 둘 이상을 확인했다면 [엑셀 대조표와 워드 요약](skills/jarvis-io/references/reports.md)을 한 번에 만들 수 있습니다. 엑셀에서는 원자료와 항목별 차이를, 워드에서는 확인이 필요한 항목과 출처를 봅니다. 별도로 지정한 그림을 두 파일에 함께 넣을 수 있습니다.

```powershell
python -I -B -X utf8 skills/jarvis-io/scripts/report.py create examples/evidence.json sample-report
python -I -B -X utf8 skills/jarvis-io/scripts/report.py verify examples/evidence.json sample-report
```

이 예제에는 Codex에 포함된 Node.js와 `@oai/artifact-tool`, Python과 python-docx가 필요합니다. `sample-report`는 새 폴더여야 합니다. 저장이 끝나면 `comparison.xlsx`, `brief.docx`와 검사 결과 `verification.json`이 생깁니다.

여러 대조 작업을 준비했다면 [여러 보고서 만들기](skills/jarvis-io/references/reports.md)에서 `batch`와 `verify-batch`를 사용하세요. 한 번 실행할 때 최대 12개 계획을 처리하고 각 결과를 별도 폴더에 보관합니다.

[공개 표를 읽고 비교하는 방법](skills/jarvis-io/web/references/tables.md)을 따라 행과 열이 합쳐진 표를 읽을 수 있습니다. 순서가 달라도 항목 이름과 상위 열 제목으로 대조합니다. 적용 기간이 다르거나 중복·누락이 있는 수치는 따로 표시합니다.

```powershell
python -I -B -X utf8 skills/jarvis-io/scripts/evidence.py examples/evidence.json
```

예제는 가상의 접수 현황과 반별 집계를 비교합니다. 다섯 항목 중 세 항목이 일치하고, 한 항목은 숫자가 다르며, 나머지 한 항목은 한쪽 숫자가 없습니다. 0명과 미집계를 구분합니다. 공개 주소는 출처 표시용입니다. 이 명령은 웹에 연결하지 않습니다.

[한글 HWPX와 PowerPoint](skills/jarvis-io/references/office.md)는 원본을 수정하지 않고 문단·병합 표·삽입 그림을 읽습니다. PowerPoint의 범주형 차트는 저장된 계열 값도 읽습니다. 한글 구역 번호와 인쇄된 쪽 번호는 다를 수 있습니다.

HWP 5는 `node jarvis.mjs office`로 본문과 표를 읽고 `find`와 `tables`로 문구 검색과 대조를 할 수 있습니다. 보호 문서는 중단하며 HWP 편집과 수식 재계산은 지원하지 않습니다.

본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다. [한컴 문서 형식 안내](https://swlab.hancom.com/support/downloadCenter/hwpOwpml)

[OpenDocument 판독 안내](skills/jarvis-io/references/open-document.md)에서 ODS 시트, ODT 본문과 표, ODP 슬라이드를 읽어 다른 문서와 직접 대조하는 방법을 확인하세요. 해당 파일 형식을 읽으며 다른 오피스 앱의 창 제어 권한은 필요하지 않습니다.

[PDF 페이지 읽기](skills/jarvis-io/references/pdf.md)에서는 한 번에 최대 16쪽을 선택해 본문, 그림과 문구 위치를 대조합니다. 이미지로만 구성된 페이지에는 선택적으로 Windows OCR을 사용합니다. 주석과 상호작용 양식 값은 별도 확인이 필요합니다. 로컬 PDF 처리에는 Pillow와 pypdfium2가 필요하며 시험에 사용한 버전은 13.0.0과 5.13.0입니다.

같은 공개 탭의 문구는 묶어 읽습니다. 공개 수치표는 연도와 열을 지정해 필요한 자료만 추출합니다. [공개 자료 대조](skills/jarvis-io/web/references/research.md) · [긴 문구 찾기](skills/jarvis-io/web/references/research-simd.md) · [화면과 그림 판독](skills/jarvis-io/web/references/vision.md)

입력 복사 비용과 정확도를 측정해 [공개 원문의 위치 검색](skills/jarvis-io/web/asm/research.wat), [두 이미지의 변경 영역](skills/jarvis-io/windows/asm/changes.wat), [큰 파일의 줄 수 집계](skills/jarvis-io/asm/scan.wat)에 직접 작성한 WebAssembly SIMD를 사용합니다. JS와 Python은 앱 연결, 문서 형식과 결과 검증을 맡습니다. 벤치마크의 개별 처리 속도를 전체 업무 속도로 해석하지 마세요.

## 실행 조건

| 기능 | 필요한 환경과 범위 |
|---|---|
| [Windows 독립](skills/jarvis-io/windows/references/standalone.md) | 전경 창, Windows x64, Python 3.12와 Pillow. OCR은 선택 의존성이 필요합니다. |
| [Windows 기존 경로](skills/jarvis-io/windows/GUIDE.md) | 지원되는 Computer Use 도구와 `@oai/sky` 또는 명시적으로 지정한 IO 연결. |
| [Chrome](skills/jarvis-io/web/GUIDE.md) | 연결된 로컬 Chrome과 지원되는 Codex 브라우저 도구. 공개 문구 발췌는 읽기 전용 DOM 조회를 지원할 때 빨라집니다. |
| [Excel](skills/jarvis-io/references/sheet.md) | Codex 번들 Node의 `@oai/artifact-tool`. 단일 표 생성, 합계 수식, 여러 범위 읽기를 지원합니다. |
| [Word](skills/jarvis-io/references/word.md) | Python 3.10+, python-docx 1.2, lxml. 이미지 삽입 시 Pillow. 새 문서와 문단별 지정 문구 수정에 사용합니다. |
| [텍스트](skills/jarvis-io/references/text.md), [그림](skills/jarvis-io/references/draw.md) | Node.js 20+. UTF-8과 자체 도형 목록을 지원합니다. |
| [줄 수 집계](skills/jarvis-io/references/scan.md) | 직접 작성한 [WebAssembly SIMD](skills/jarvis-io/asm/scan.wat)와 JS 대체 경로가 포함됩니다. |

Excel 패키지를 찾지 못하면 Codex에서 제공하는 Node를 사용하거나 신뢰할 수 있는 패키지 폴더를 `CODEX_NODE_MODULES`로 지정합니다. Word용 Python은 `JARVIS_IO_PYTHON`에 절대 경로를 지정해 진단할 수 있습니다. 진단기가 Python을 찾지 못해도 해당 환경에서 직접 Python을 선택할 수 있습니다. 설치 도구는 이들 프로그램이나 확장을 자동 설치하지 않습니다.

## 파일 예제

### 양식 하나로 여러 문서 만들기

Word, 한글 HWPX 또는 PowerPoint 양식에 [표의 행별로 다른 값](skills/jarvis-io/references/fill.md)을 채울 수 있습니다. “입력한 표에서 구분 열을 확인하고 품목별 문서를 만들어 줘”처럼 양식과 표를 지정하세요. 한 번에 최대 128개 사본을 만들고 각각 원자료와 대조합니다. 문서와 표는 작업 폴더에 두고 새 출력 폴더 이름을 고릅니다.

```powershell
node jarvis.mjs word create examples/fill-template.json template.docx
node jarvis.mjs sheet create examples/sheet.json items.xlsx
node jarvis.mjs fill check template.docx items.xlsx examples/fill.json
node jarvis.mjs fill create template.docx items.xlsx examples/fill.json individual
node jarvis.mjs fill verify template.docx items.xlsx examples/fill.json individual
```

### 원문과 표 대조

원문에서 여러 구간을 대조할 때 `node jarvis.mjs lines report.txt 3:5 120 501:506`처럼 [줄 범위](skills/jarvis-io/references/scan.md)를 한 번에 지정할 수 있습니다. 최대 128구간의 경계를 한 번에 찾고 요청한 순서와 원래 줄바꿈을 유지합니다.

형식이 다른 자료에서 문구를 확인할 때는 [원문 검색](skills/jarvis-io/references/find.md)을 사용하세요. `find`는 예를 들어 엑셀 B12, 워드 표의 5행 1열, PDF의 1쪽처럼 위치를 돌려줍니다. 원본 경로와 인용 문구 주변은 기본 응답에 넣지 않습니다.

[파일 속 표 직접 대조](skills/jarvis-io/references/tables.md)에서는 XLSX·DOCX·HWP·HWPX·PPTX·PDF·ODS·ODT·ODP·CSV·TSV 중 서로 다른 자료를 조합할 수 있습니다. PDF는 글자 위치와 셀 경계를 대조합니다. 필요한 부분만 골라 읽고 기준이 다른 값이나 중복·빠진 항목을 가려냅니다. 다음은 가상 자료로 처음부터 끝까지 확인하는 예시입니다.

```powershell
node jarvis.mjs report create examples/evidence.json sample-source
$inputs = @('--source','desk','sample-source/comparison.xlsx','--source','teams','sample-source/brief.docx')
node jarvis.mjs tables compare examples/local-tables.json @inputs
node jarvis.mjs tables report examples/local-tables.json sample-result @inputs
node jarvis.mjs tables verify examples/local-tables.json sample-result @inputs
```

Word DOCX, 한글 HWPX와 PowerPoint PPTX의 문단이나 표 셀을 바꿀 때는 [사본 편집 안내](skills/jarvis-io/references/office.md)를 참고하세요. `node jarvis.mjs edit check`로 먼저 변경 가능 여부를 확인하고 `edit create`로 새 파일을 만듭니다. 서식이 다른 구간에 걸친 문구는 구간별로 교체할 글자를 직접 지정해야 합니다.

저장소 최상위에서 아래 예제를 실행합니다. 출력 폴더는 비어 있는 새 작업 위치여야 합니다. 생성기는 같은 이름의 파일을 덮어쓰지 않습니다. UI와 별도로 실행되므로 현재 열린 문서의 미저장 변경은 반영되지 않습니다.

```powershell
New-Item -ItemType Directory -Path ./outputs
node skills/jarvis-io/scripts/text.mjs create examples/text.json outputs/notice.txt
node skills/jarvis-io/scripts/scan.mjs outputs/notice.txt
node skills/jarvis-io/scripts/draw.mjs create examples/drawing.json outputs/art.svg
node skills/jarvis-io/scripts/sheet.mjs create examples/sheet.json outputs/stock.xlsx
node skills/jarvis-io/scripts/sheet.mjs read outputs/stock.xlsx 준비물 B2 B5:D8 D8
python -B -X utf8 skills/jarvis-io/scripts/word.py create examples/word.json outputs/plan.docx
python -B -X utf8 skills/jarvis-io/scripts/word.py read outputs/plan.docx --table 1 --rows 2:3
```

예제 합계는 6,000원입니다. 승인된 로컬 자료만 사용하세요. 매핑된 드라이브와 온라인 전용 파일은 자동으로 식별할 수 없습니다. 인증이나 승인, 보안 정책이 필요한 지점은 사용자의 기존 규칙을 따릅니다. 이 프로젝트는 별도 상주 서비스나 원격 제어 서버를 설치하지 않습니다.

## 성능과 테스트

한 Windows PC에서 예열한 독립 경로의 계산기 판독은 16.31ms, 숫자 클릭과 초기화는 검증 포함 233.65ms였습니다. 별도 셸 시작, 승인 대기, 모델 응답은 이 수치에 들어가지 않습니다. 실제 작업 전체가 100배 빨라졌다는 뜻은 아닙니다. [v5 결과](bench/v5.md), [v4 결과](bench/v4.md)와 [v3 기록](bench/README.md)을 함께 확인하세요.

```powershell
node --test tests/*.test.mjs
python -B -X utf8 -m unittest discover -s tests
node bench/summary.mjs
node bench/v4.mjs
node bench/v5.mjs
node bench/v6.mjs
node bench/v7-changes.mjs
node bench/research.mjs
node bench/web-batch.mjs
python -I -B bench/v7-preview.py
node bench/changes.mjs
node bench/scan.mjs
node bench/files.mjs ./outputs
```

Node의 테스트는 실제 마우스나 키보드를 사용하지 않습니다. Excel 통합 테스트는 패키지가 없을 때 건너뜁니다. 파일 성능 측정은 합성 자료로 새 하위 폴더를 만들어 결과를 남깁니다. SIMD 원본의 선택적 재빌드 절차는 [build.mjs](skills/jarvis-io/asm/build.mjs)에 있습니다.

Independent Codex skills for Windows, Chrome and local documents. Run `node install.mjs --dry-run`, then `node install.mjs` from the extracted release. Start a new Codex conversation and use `$jarvis-io`. This project is independent of OpenAI and the third-party IO servers.
