# Desk IO for Codex

Windows · Chrome · Excel · Word · UTF-8 · SVG

**한 번의 요청으로 화면에서 자료를 확인하고 파일로 정리하는 Codex 스킬 모음**입니다. 같은 컴퓨터에서 이미 연결된 도구와 로컬 파일을 사용합니다. 계정·브라우저 프로필·보안 권한을 복제하지 않습니다.

> `$desk-io 공개 페이지에 있는 행사 일정과 준비물을 확인해 줘. 엑셀에는 항목별 수량과 예산을 정리하고, 워드에는 한 페이지 안내문을 만들어 줘. 두 파일의 날짜와 금액도 맞춰 봐.`

[최신 릴리스](https://github.com/Ulsancl/codex-desk-io/releases/latest) · [v7 실측과 한계](bench/v7.md) · [CLI 연결 안내](skills/win-io/references/mcp.md) · [독립 모드](skills/win-io/references/standalone.md)

## v7.1 여러 자료와 시트 검산

- 연도가 첫 열인 [공개 텍스트 표](skills/web-io/references/research.md)에서 필요한 연도와 열을 지정할 수 있습니다. 쿼리 없는 HTTPS 텍스트 주소와 브라우저의 표시 제목을 확인합니다.
- [Excel 여러 시트 조회](skills/desk-io/references/sheet.md)는 파일을 한 번만 엽니다. `sheet.mjs read-book`으로 여러 영역을 읽거나, 신뢰할 수 있는 저장된 파일의 원시 값은 `read_cached.py`로 확인하세요. 수식에 저장된 결과가 없으면 빠른 조회가 중단됩니다. 저장값의 최신 여부는 별도로 확인하세요.
- Word에서 일반 입력 직후 커서가 잠깐 사라지면 최대 250ms 동안 원래의 편집 위치가 돌아오는지 확인합니다. 현재 문서에 다른 위치가 선택된 경우에는 자동으로 타이핑하지 않습니다. Esc 중지는 계속 적용됩니다.

## v7 작업 표시와 Esc 중지

![직접 그린 예시 문서에 실행 중 표시와 클릭 위치가 보이는 예시](examples/indicator.png)

독립 모드에서 작업 중인 창에 테두리와 상태가 나타납니다. 마우스를 움직이거나 키를 누르면 입력이 끝난 뒤 선택된 창과 화면을 다시 확인합니다. 기존 내용과 편집 위치가 같으면 이어서 실행합니다. 창·문서·선택이 달라진 경우에는 진행 상황을 유지하고 새 화면을 검토합니다. 창을 강제로 전환하지 않습니다.

- **Esc**는 현재 작업을 중지합니다. 키를 떼도 자동 재개하지 않습니다. 사용자 요청으로 재개할 때는 새 화면을 확인합니다. 이미 전달된 입력을 되돌리거나 별도 앱·다른 도구까지 중지하지는 않습니다.
- 직접 실행은 실행 중에만, CLI 연결은 화면 요청과 입력 처리 중 및 다음 동작을 준비한 최대 45초 동안 Esc를 확인합니다. 임의 키를 기록하거나 키보드 훅을 설치하지 않습니다. 보호된 창, 승인 거절, 앱의 접근 제한은 그대로 적용합니다.
- Windows에서 독립 모드를 준비한 뒤 `python -I -B bench/v7-indicator.py --show`로 전용 창에서만 표시를 시험할 수 있습니다. 직접 Esc를 눌러 보려면 `--show` 대신 `--until-escape`를 씁니다.
- [공개 탭의 근거 대조](skills/web-io/references/research.md)는 같은 탭에 대한 요청을 묶습니다. 이미 확인한 공개 원문의 [문구 검색](skills/web-io/references/research-simd.md)과 두 이미지의 [픽셀 비교](skills/win-io/asm/changes.wat)는 직접 작성한 WebAssembly SIMD를 사용합니다. Windows 제어와 MCP 연결은 Python, 웹 도구 연동은 JavaScript를 사용합니다.

## v6 CLI 전용 MCP와 문서 작업

`codex --profile desk-io`로 시작하면 `desk_native`가 전경의 Excel·Word·메모장 문서를 확인하고 키보드로 입력과 저장을 수행할 수 있습니다. `health`로 연결을 점검하고, `observe`로 편집 영역을 보고, `act`로 확인한 대상에 한 번만 입력합니다. 저장한 뒤에는 파일을 다시 읽어야 완료를 확인할 수 있습니다.

- 한 PC에서 세 앱의 입력·저장·재열기를 비교한 첫 24회에서 두 방식 모두 내용이 일치했습니다. 로컬 MCP로 전체 시간 중앙값이 17.9~24.4% 줄었습니다. 추가 저장 시험은 12회 중 8회가 완료됐고 4회는 창이 뒤에 있어 입력 전에 멈췄습니다. 이 비교에서 사람의 승인 대기는 0초였고 모델 응답 시간은 제외했습니다.
- 실제 대화형 CLI에서 사람이 승인한 메모장 화면 확인은 시작부터 답변까지 60.32초였습니다. CLI에서 직접 확인한 범위는 연결과 화면 읽기입니다. 입력·저장은 로컬 시험 프로그램이 같은 서버에 연결해 수행했습니다. 비대화형 `codex exec`에서는 사람의 승인이 필요한 요청이 취소됐습니다.
- 파일로 작업할 때 [`sheet.mjs create-read`](skills/desk-io/references/sheet.md)는 Excel 생성, 내용 검증, 최종 저장본 대조와 범위 조회를 한 번에 합니다. 일반 웹 조사, Chrome 탭 분석과 파일 처리에 CLI 전용 프로필이 필요하지 않습니다.
- CLI 서버는 선택 사항입니다. 먼저 아래의 스킬 설치와 독립 모드 준비를 마치세요. 기본 Codex 설정에는 추가되지 않습니다. 이전 측정과 지원 범위는 [v5 실측](bench/v5.md)에 있습니다.

## v5 독립 Windows 모드

`$win-io 독립 모드로 지금 선택한 계산기 숫자를 화면에서 확인해 줘. 내장 Computer Use는 쓰지 마.`

활성 창 확인, 이미지 읽기, 한글 OCR, 마우스 이동·클릭·스크롤, 한 줄 텍스트와 계산기 숫자 입력을 로컬 프로세스에서 처리합니다. 원본 IO 서버나 내장 Computer Use 없이 동작합니다. CLI의 로컬 명령 실행 권한과 정상적인 Windows 데스크톱은 필요합니다. 실행 중인 다른 앱을 무작정 조작하거나 Windows 보호 정책을 바꾸지 않습니다.

- **전경 창 하나, 화면 확인 한 번당 입력 한 건**이 원칙입니다. v5에서는 사용자 입력이 감지되면 요청을 중단했습니다. v7의 재확인 동작은 위에서 설명합니다.
- v5에서 실기로 검증한 대상은 Windows 계산기와 일회용 Win32 테스트 창입니다. v6에서 기존 파일명이 보이는 문서 창 세 종류를 추가 검증했습니다.
- [x64 SSE2 소스](skills/win-io/asm/pixels.S)는 실험용입니다. 시험 PC의 애플리케이션 제어 정책이 DLL 로드를 차단해 바이너리는 제공하지 않습니다. [화면 변화 비교](skills/win-io/asm/changes.wat)와 [줄 수 집계](skills/desk-io/asm/scan.wat)는 WebAssembly SIMD로 구현했습니다.

## v4의 화면 분석

`$web-io 지금 지정한 탭에서 행사 일정을 읽고, 그래프에서 가장 높은 날과 수량을 찾아 본문과 연결해 설명해 줘.`

이 요청은 화면에서 실제 그림을 보고 축·값·색을 판독합니다. 표와 본문은 구조를 살려 대조합니다. [Chrome 판독 방법](skills/web-io/references/vision.md)은 사용자가 지정한 페이지에만 적용합니다. 이미지가 잘렸거나 내용이 바뀌었다면 확인한 범위를 알립니다.

![화면 분석용 그래프 예시](examples/scene/graphic.svg)

Windows에서는 창이 많은 경우에도 지정한 창의 여러 접근성 조건을 함께 검사합니다. [선택형 빠른 창 판독](skills/win-io/references/frame.md)은 허용된 단일 Windows 창에만 적용하는 읽기 전용 기능입니다. 별도 캡처 기술을 명시적으로 허용한 경우에 사용합니다. 입력에는 해당 도구가 요구하는 관찰과 확인이 여전히 필요합니다.

## 설치

다른 컴퓨터의 Codex에서 다음과 같이 요청할 수 있습니다.

> https://github.com/Ulsancl/codex-desk-io 의 최신 정식 릴리스 소스와 설치 파일을 검토하고 이 컴퓨터의 사용자 스킬로 설치해 줘. 기존 동명 스킬이 있으면 변경점을 확인하고 백업해 줘. 설치 후에는 --check와 doctor로 확인해 줘. 보안 설정이나 확장은 건드리지 마.

직접 설치하려면 릴리스 ZIP의 SHA-256을 대조하고 압축을 풉니다. `install.mjs`가 있는 폴더에서 **Node.js 20 이상**으로 실행합니다. 별도 패키지 설치는 필요하지 않습니다.

```powershell
node install.mjs --dry-run
node install.mjs
node install.mjs --check
node skills/desk-io/scripts/doctor.mjs
```

기본 위치는 `$HOME/.codex/skills`입니다. `CODEX_HOME`을 설정했다면 그 아래의 `skills`를 씁니다. 다른 위치는 `--dest "경로"`로 지정합니다. 새 Codex 대화에서 `$desk-io`, `$win-io`, `$web-io`를 호출하세요.

- 기존 동명 스킬이 다르면 기본 설치는 중단됩니다. 내용 확인 후 `node install.mjs --upgrade`를 실행하면 현재 버전을 먼저 백업합니다. 사용자 작업 파일은 설치 폴더 밖에 보관하세요.
- 설치 때 출력된 `Backup` 경로를 사용해 `node install.mjs --restore "백업 경로"`로 복구합니다. 최초 설치도 되돌릴 수 있습니다. 이후 직접 수정한 파일은 덮어쓰지 않습니다. 다른 설치 위치를 썼다면 같은 `--dest`를 덧붙입니다.
- `--check`는 설치본과 지금 실행한 소스의 일치 여부만 검사합니다. 종료 코드 0은 일치, 1은 변경 필요, 2는 오류입니다. `doctor.mjs`는 파일 도구 의존성을 점검합니다. 두 명령 모두 실제 UI를 조작하지 않습니다.

## 독립 모드 추가 준비

Windows x64에서 Python 3.12와 Pillow가 필요합니다. 한국어 OCR은 Windows에 해당 인식 언어가 있어야 합니다. 아래는 신뢰할 수 있는 Python과 PyPI 사용을 승인한 환경에서 **새 가상 환경**을 만드는 선택 절차입니다. 기존 환경이 있으면 먼저 상태를 확인하세요. 기본 스킬 설치만으로 패키지가 설치되지는 않습니다.

```powershell
$envPath = Join-Path $env:LOCALAPPDATA 'DeskIO\python-ocr-v5'
if (Test-Path -LiteralPath $envPath) { throw '기존 환경을 확인하세요.' }
python -m venv $envPath
$py = Join-Path $envPath 'Scripts\python.exe'
& $py -I -m pip install --only-binary=:all: -r skills/win-io/requirements-ocr.txt
node skills/desk-io/scripts/doctor.mjs
```

사용할 때는 [준비 → 입력 → 결과 확인](skills/win-io/references/standalone.md) 순서를 따르세요. 테스트를 직접 실행하려면 [측정 안내](bench/v5.md)를 확인하세요. 설치 프로그램은 로컬 권한, 보안 설정, 병렬 작업 한도를 바꾸지 않습니다.

## CLI 전용 연결 설치

아래 명령은 선택한 환경의 `CODEX_HOME`에 `desk-io.config.toml`을 별도로 만듭니다. 먼저 첫 명령으로 내용을 검토하세요. 이미 다른 내용의 프로필이 있으면 중단합니다. 설치본과 소스 파일이 일치해야 합니다.

```powershell
node cli-profile.mjs
node cli-profile.mjs --install
node cli-profile.mjs --check
codex --profile desk-io mcp get desk_native
codex --profile desk-io
```

세션에서 “`desk_native`의 `health`로 연결만 확인해 줘”라고 요청합니다. 화면 확인과 입력은 승인 절차를 유지합니다. 전경 창이 바뀌면 중단하고 대상을 다시 확인합니다. [지원하는 문서 형식과 작업 예시](skills/win-io/references/mcp.md)를 확인하세요.

## 바로 쓰기

| 요청 | 동작 |
|---|---|
| `$desk-io 이 폴더의 허용된 자료로 비용표와 요약문을 만들어 줘.` | 파일을 직접 처리하고 결과를 다시 읽어 수치 대조 |
| `$web-io 이 링크 두 개에서 신청 마감과 참석 조건을 비교해 줘.` | 기존 탭을 보존하고 공개 문구를 한 번에 발췌 |
| `$win-io 지정한 앱의 현재 저장 상태만 확인해 줘.` | 지정한 창만 식별하고 가능한 경우 접근성 정보부터 확인 |
| `$desk-io 이 텍스트에서 한 문구를 정확히 세 군데만 고쳐 별도 저장해 줘.` | 일치 개수와 충돌을 확인하고 UTF-8 사본 작성 |
| `$desk-io 해가 뜨는 바다와 돛단배를 편집 가능한 SVG로 만들어 줘.` | 도형과 글자를 묶어 로컬 SVG로 출력 |

![Desk IO로 생성한 물빛의 아침 예제](examples/drawing.svg)

## 실행 조건

| 기능 | 필요한 환경과 범위 |
|---|---|
| [Windows 독립](skills/win-io/references/standalone.md) | 전경 창, Windows x64, Python 3.12와 Pillow. OCR은 선택 의존성이 필요합니다. |
| [Windows 기존 경로](skills/win-io/SKILL.md) | 지원되는 Computer Use 도구와 `@oai/sky` 또는 명시적으로 지정한 IO 연결. |
| [Chrome](skills/web-io/SKILL.md) | 연결된 로컬 Chrome과 지원되는 Codex 브라우저 도구. 공개 문구 발췌는 읽기 전용 DOM 조회를 지원할 때 빨라집니다. |
| [Excel](skills/desk-io/references/sheet.md) | Codex 번들 Node의 `@oai/artifact-tool`. 단일 표 생성, 합계 수식, 여러 범위 읽기를 지원합니다. |
| [Word](skills/desk-io/references/word.md) | Python 3.10+, python-docx 1.2, lxml. 이미지 삽입 시 Pillow. 새 문서와 문단별 지정 문구 수정에 사용합니다. |
| [텍스트](skills/desk-io/references/text.md), [그림](skills/desk-io/references/draw.md) | Node.js 20+. UTF-8과 자체 도형 목록을 지원합니다. |
| [줄 수 집계](skills/desk-io/references/scan.md) | 직접 작성한 [WebAssembly SIMD](skills/desk-io/asm/scan.wat)와 JS 대체 경로가 포함됩니다. |

Excel 패키지를 찾지 못하면 Codex에서 제공하는 Node를 사용하거나 신뢰할 수 있는 패키지 폴더를 `CODEX_NODE_MODULES`로 지정합니다. Word용 Python은 `DESK_IO_PYTHON`에 절대 경로를 지정해 진단할 수 있습니다. 진단기가 Python을 찾지 못해도 해당 환경에서 직접 Python을 선택할 수 있습니다. 설치 도구는 이들 프로그램이나 확장을 자동 설치하지 않습니다.

## 파일 예제

저장소 최상위에서 아래 예제를 실행합니다. 출력 폴더는 비어 있는 새 작업 위치여야 합니다. 생성기는 같은 이름의 파일을 덮어쓰지 않습니다. UI와 별도로 실행되므로 현재 열린 문서의 미저장 변경은 반영되지 않습니다.

```powershell
New-Item -ItemType Directory -Path ./outputs
node skills/desk-io/scripts/text.mjs create examples/text.json outputs/notice.txt
node skills/desk-io/scripts/scan.mjs outputs/notice.txt
node skills/desk-io/scripts/draw.mjs create examples/drawing.json outputs/art.svg
node skills/desk-io/scripts/sheet.mjs create examples/sheet.json outputs/stock.xlsx
node skills/desk-io/scripts/sheet.mjs read outputs/stock.xlsx 준비물 B2 B5:D8 D8
python -B -X utf8 skills/desk-io/scripts/word.py create examples/word.json outputs/plan.docx
python -B -X utf8 skills/desk-io/scripts/word.py read outputs/plan.docx --table 1 --rows 2:3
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

Node의 테스트는 실제 마우스나 키보드를 사용하지 않습니다. Excel 통합 테스트는 패키지가 없을 때 건너뜁니다. 파일 성능 측정은 합성 자료로 새 하위 폴더를 만들어 결과를 남깁니다. SIMD 원본의 선택적 재빌드 절차는 [build.mjs](skills/desk-io/asm/build.mjs)에 있습니다.

Independent Codex skills for Windows, Chrome and local documents. Run `node install.mjs --dry-run`, then `node install.mjs` from the extracted release. Start a new Codex conversation and use `$desk-io`. This project is independent of OpenAI and the third-party IO servers.
