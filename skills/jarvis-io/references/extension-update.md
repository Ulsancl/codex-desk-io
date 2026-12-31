# 기존 Chrome 확장 파일만 업데이트하기

[새 사이트용 선택 권한](https-access.md)을 추가하는 경우 `update`에 `--optional-https`를 명시한다. 아래 일반 20.x 업데이트와 달리 21은 매니페스트의 선택 권한 선언이 달라진다. 실제 사용자 권한은 파일 설치로 부여되지 않는다.

Jarvis IO 확장이 이미 등록되어 있고 사이트 목록을 바꾸지 않을 때 선택한다. 수동 설치 상태의 새 확장이나 아직 연결하지 않은 프로필은 [최초 연결](automatic-chrome.md)을 확인한다. 이 명령은 Windows CLI에서만 사용한다. 스킬 설치와 MCP 연결만으로는 Chrome 확장을 교체하지 않는다.

## 미리 보기

```powershell
$plan = node jarvis.mjs chrome update | ConvertFrom-Json
$plan | Select-Object status, current_version, target_version, site_count, files, changes_pairing, changes_permissions
```

이 단계는 폴더를 만들거나 Chrome을 실행하지 않는다. 확인된 20.0.0 또는 20.1.0의 코드에서 20.2.0으로 갈 때 사용할 수 있다. 버전 숫자가 같아도 배포본의 내용과 다른 파일이 있으면 멈춘다. `unchanged`이면 이미 교체할 파일이 없다. 브라우저가 그 버전을 실행하고 있는지는 따로 확인한다.

변경 목록은 표 판독기, 백그라운드 처리, 미리 보기 코드와 `manifest.json`의 버전 항목뿐이다. 원래 프로필, 폴더 경로, 키와 사이트 목록은 유지한다. 새 사이트 추가, 확장 활성화, 개발자 모드 변경이나 브라우저 재시작은 이 명령에 포함되지 않는다.

## 사용자가 파일 교체를 승인했을 때만

진행 중인 Jarvis IO 웹 요청이 끝났는지 확인하고, 교체 대상, 사이트 수, 변경 권한이 없는지 점검한다. 검토값은 해당 미리 보기와 지금 파일의 일치를 확인한다. 사용자의 허가를 대신하지 않는다.

```powershell
node jarvis.mjs chrome update --apply --reviewed $plan.reviewed
```

지정된 폴더 외부에 이전 공개 코드 세 개와 확인 기록을 보관한다. 연결 키 파일과 사이트 목록이 든 설정 파일은 백업에 복사하지 않는다. 파일은 한 번에 하나씩 교체하고 버전 표시는 마지막에 갱신한다. 완료 응답의 `backup_id`로 나중에 이전 파일을 복원할 수 있다.

Chrome에 적용하려면 사용자가 원래 프로필의 확장 관리 화면에서 Jarvis IO를 새로고침한다. 사이트 권한 변경이 생기면 그 내용을 따로 확인한다. 승인된 경우에만 [실제 연결 상태](automatic-chrome.md)를 확인한다. `verified`만으로 새 코드가 실행 중이거나 사이트 접근이 승인됐다고 보고하지 않는다.

## 작업이 중단되면

```powershell
node jarvis.mjs chrome update --backups
```

현재 연결에 해당하는 저장 번호만 확인한다. 개인 폴더나 다른 프로필은 검색하지 않는다. 저장 번호가 없거나 기록한 검증값과 내용이 다르면 임의로 파일을 바꾸지 않는다. 임시 교체 파일을 쓰던 중의 종료, 사용자가 따로 수정한 코드, 접근 거절은 별도 확인이 필요하다.

사용자가 원하는 방향 하나를 미리 보고 선택한다. 아래에서 `$id`는 앞 단계에서 확인한 `backup_id`다.

```powershell
$next = node jarvis.mjs chrome update --resume $id | ConvertFrom-Json
$undo = node jarvis.mjs chrome update --restore $id | ConvertFrom-Json
```

- 중단된 업데이트를 마치도록 허가받았다면 `node jarvis.mjs chrome update --resume $id --apply --reviewed $next.reviewed`를 사용한다.
- 직전 코드로 돌아가도록 허가받았다면 `node jarvis.mjs chrome update --restore $id --apply --reviewed $undo.reviewed`를 사용한다.

교체 전에 검토한 파일과 같은 내용인지 다시 확인한다. 이전 코드와 새 코드가 섞인 상태에서는 활성 연결을 시도하지 않는다. 복원도 사용자가 Chrome에서 해당 확장을 새로고침해야 반영된다.
