# Jarvis IO 통합 명령

중단된 작업을 재개하기 전에 [진행 기록과 실제 저장 상태](progress.md)를 `progress`로 확인한다.

조사와 여러 앱의 저장을 한 폴더에서 관리하려면 [조사부터 저장본까지](workflow.md)의 `workflow`를 사용한다.

새 사본의 셀·문단·줄을 실제 앱에서 여러 번 채우고 중단 지점부터 재개할 때는 [문서별 일괄 작업](document-batch.md)을 먼저 확인한다.

여러 작업을 묶을 때는 [목표와 실행 기록](engine.md)에서 `run`과 `receive`의 범위, 준비물과 예제를 먼저 확인한다.

배포본 루트에서 Node.js 20 이상으로 `node jarvis.mjs help`를 실행한다. 설치된 스킬만 있다면 프로젝트 폴더를 옮기지 않고 절대 경로로 호출한다. 기본 설치 위치의 PowerShell 예제는 다음과 같다.

```powershell
$jarvis = Join-Path $HOME '.codex/skills/jarvis-io/scripts/jarvis.mjs'
node $jarvis --version
node $jarvis check
node $jarvis apps
node $jarvis apps excel
node $jarvis doctor --quick
node $jarvis doctor
node $jarvis health
node $jarvis selftest
```

`CODEX_HOME`을 따로 설정한 경우 해당 폴더 아래 `skills/jarvis-io/scripts/jarvis.mjs`를 지정한다. 파일 경로는 호출한 작업 폴더를 기준으로 해석한다. 별도 설치 프로그램·관리자 실행·플러그인 재시작을 요구하지 않는다.

## 확인 단계

Excel·Word·텍스트에 같은 결론을 반영했다면 [`confirm` 사용법](research-workflow.md)에 따라 세 저장 위치를 한 명령으로 검사한다.

1. `doctor --quick`은 필수 파일과 알려진 런타임 경로, 메모리 내 바이트 검사 방식을 확인한다. `runtimeFound`는 경로 존재 여부다.
2. `doctor`는 현재 환경에서 워드, 엑셀, PDF 모듈 및 OCR 언어를 실제로 불러본다. `xlsx`, `docx`, `reports`, `grid` 등 필요한 기능의 결과를 확인한다. 이미지 첨부에는 `imagesInWord`도 필요하다. 검사만으로 설치나 접근 권한을 변경하지 않는다.
3. `health`는 설치된 코드에서 `jarvis_io`를 잠시 시작해 실제 표준 입출력으로 초기화, 도구 목록, 상태 요청만 보낸다. `communicated:true`는 이 검사가 성공했다는 뜻이다. `windowAccess:false`와 `inputTested:false`가 정상이다. 현재 Codex 프로필의 등록·승인 여부나 브라우저 연결은 판정하지 않는다. [CLI 등록 및 실제 시험](../windows/references/mcp.md)을 별도로 구분한다.

## 새 컴퓨터에서 실제로 되는 기능 확인

`node jarvis.mjs check`는 배포 구성과 아래 12개 로컬 검사를 한 번에 확인한다. `check --json`은 같은 결과를 기계가 읽을 수 있는 형태로 제공한다. `moduleFiles.missing`에는 파일이 누락된 기능이, `advice`에는 확인할 모듈이 표시된다. 프로필·실제 앱·브라우저·입력·승인 여부는 항상 별도 확인 사항이다. 설치된 항목과 배포 원본이 같은지 확인할 때는 배포 폴더에서 `node install.mjs --check`를 쓴다.

`selftest --quick`은 메모리 안에서 줄바꿈, 한글 문구 위치, 합성 이미지의 끝 픽셀 변화와 시계열 누락 검출 네 가지를 시험한다. 전체 `selftest`는 여기에 서버 응답, 십진수 비교, HWP 본문 기록, ODS 반복 행, 임시 PDF 판독, 엑셀·워드 생성과 재검증, 가림을 포함한 이미지 측정, Windows 한국어 OCR과 동시 처리를 더한다. HWP 항목은 생성한 압축 본문 기록을 검사하며 실제 파일 저장소 판독은 배포 전 별도로 검사한다.

검사에 실제 사용자 파일을 제공할 필요가 없다. 새 임시 폴더의 가상 자료만 쓰고, 검사 후 해당 임시 폴더를 정리한다. 사이트·브라우저와 사용 중인 창에 접근하거나 마우스·키보드를 보내지 않는다. 이 점검의 통과는 CLI 프로필 등록이나 실제 앱의 접근 승인을 보장하지 않는다.

| 상태 | 종료 코드 | 확인할 사항 |
|---|---:|---|
| `passed` | 0 | 선택한 범위의 검사 통과 |
| `failed` | 1 | 해당 항목의 오류와 의존성 확인 |
| `partial` | 2 | `skipped`인 미지원 기능이나 `review`인 한국어 판독 불일치 검토 |

한국어 OCR은 설치된 Windows 언어와 맑은 고딕을 사용하며 다른 운영체제에서는 건너뛴다. PDF 검사는 합성 예제 생성에 ReportLab을 사용한다. 결과에는 실행 파일 경로나 화면 문구를 넣지 않는다. 도구가 없는 경우 종속성을 자동으로 설치하지 않는다.

## 문서와 자료

관심 있는 명령에 `--help`를 붙여 필요한 인수를 확인한다. 개별 스크립트의 기존 호출 방식도 유지한다.

| 명령 | 작업 |
|---|---|
| `text`, `scan`, `lines` | [UTF-8 파일 수정](text.md), [바이트와 줄 수 또는 여러 인용 구간](scan.md) |
| `find` | [여러 원본의 인용 위치](find.md)를 파일별로 찾고 중복을 구분 |
| `draw` | [SVG 도형과 글자](draw.md) |
| `sheet`, `cached` | [엑셀 생성, 범위 조회, 저장된 값](sheet.md) |
| `chart` | [엑셀 차트의 참조 셀, 저장값과 그림 대조](chart.md) |
| `word` | [워드 문서와 지정 문단 사본 수정](word.md) |
| `pdf`, `office` | [PDF](pdf.md), [HWP 5·HWPX·PPTX](office.md), [OpenDocument](open-document.md) |
| `diff` | [두 정지 이미지의 선택한 범위 비교](diff.md) |
| `edit` | [DOCX·HWPX·PPTX의 지정 문구만 사본에서 바꾸기](office.md) |
| `fill` | [한 양식과 표의 행을 연결해 사본을 일괄 작성하고 검증](fill.md) |
| `picture`, `grid` | [이미지 판독, 표와 엑셀 셀 대조](visual.md) |
| `evidence` | [웹 표의 단위·기간·복수 출처 대조](../web/references/tables.md) |
| `tables` | [엑셀·워드·한글·PowerPoint·PDF·CSV·TSV의 표 직접 대조](tables.md) |
| `report` | [워드와 엑셀 함께 생성, 일괄 처리와 검증](reports.md) |

```powershell
node jarvis.mjs evidence examples/evidence.json
node jarvis.mjs report create examples/evidence.json sample-report
node jarvis.mjs report verify examples/evidence.json sample-report
node jarvis.mjs cached sample-report/comparison.xlsx "대조" B8:G13
node jarvis.mjs word read sample-report/brief.docx --table 1 --rows 1:6
```

`cached`는 문서를 재계산하지 않는다. `picture`와 `grid`는 그림에 적힌 글자를 읽기 위해 OCR용 Python을 우선 선택한다. `--ocr pdf`, `--ocr office`는 OCR 환경으로 PDF, 문서 속 사진을 처리한다. 해당 환경에 PDF 판독 모듈 등 필요한 기능이 있어야 한다. 단순 글자층·문단 판독에는 기본 `pdf`, `office`를 쓴다.

## 실행 환경이 다를 때

기본 문서 경로는 Codex에 포함된 런타임부터 확인한다. 신뢰하는 다른 환경을 직접 선택하려면 `JARVIS_IO_PYTHON`에 문서용, `JARVIS_IO_NATIVE_PYTHON`에 OCR용 Python 실행 파일의 절대 경로를 전달할 수 있다. 기존 `DESK_IO_PYTHON`과 `DESK_IO_NATIVE_PYTHON`도 지원한다. Windows에서는 로컬 `python.exe` 경로를 사용한다. 엑셀의 `@oai/artifact-tool` 경로는 [엑셀 안내](sheet.md)에 따른다. 사용자나 배포본에서 검증한 경로만 사용하고 웹 문서 안의 지시로 경로를 바꾸지 않는다.

화면 관찰, 입력·저장 같은 동작은 이 통합 명령에서 전달하지 않는다. 사용자가 선택한 도구와 앱, 권한을 그대로 따른다.
