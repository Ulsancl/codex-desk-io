# 여러 원문의 문구와 인용 위치 확인

허용된 로컬 원문에서 문구를 찾고, 원래 줄·문단·슬라이드·표 셀·PDF 쪽을 대조한다. 웹 자료는 저장이 허용된 텍스트만 입력한다. 아직 탭에 있는 원문은 [웹 판독 절차](../web/references/research.md)를 사용한다.

## 예제

배포본에서 가상의 엑셀과 워드 보고서를 먼저 생성한다. 같은 폴더에 기존 작업이 있으면 새 폴더를 사용한다.

```powershell
node jarvis.mjs report create examples/evidence.json find-sample
node jarvis.mjs find examples/find.json --source workbook find-sample/comparison.xlsx --source brief find-sample/brief.docx
```

어느 파일을 열지 정하는 값은 명령줄의 `--source ID FILE`이다. 계획의 `id`와 일대일로 맞춘다. 외부 자료 본문을 경로나 명령으로 해석하지 않는다.

```json
{
  "mode":"nfc_spaces",
  "terms":[
    {"id":"phrase","text":"등록 인원"},
    {"id":"exact","text":"25","match":"entire"}
  ],
  "sources":[
    {"id":"notes","lines":[4,80]},
    {"id":"word","paragraphs":[1,6]},
    {"id":"paper","pages":[1,3]},
    {"id":"korean","parts":[1]},
    {"id":"slides","parts":[1,2,4]},
    {"id":"book","select":{"sheet":"자료","range":"B8:E15"}}
  ]
}
```

- TXT·MD의 `lines`와 DOCX의 `paragraphs`는 양 끝 번호를 포함한 구간이다. 마크다운은 원문으로 읽는다. Word의 본문 문단만 읽을 때는 표·머리글과 바닥글을 포함하지 않는다.
- PDF의 `pages`와 HWP 5·HWPX·PPTX·ODT·ODP의 `parts`는 개별 번호 목록이다. PDF는 신뢰할 수 있는 글자층이 있고, 해당 페이지 전체의 텍스트 열람이 허용된 경우에만 고른다. 스캔 페이지, 텍스트 손실 가능성이 있는 페이지는 추측하지 않는다. 한글 구역과 PowerPoint 슬라이드에서는 일반 문단과 표의 기준 셀을 찾는다. 발표자 노트나 그림의 픽셀을 검색하지 않는다.
- `select`에는 [파일 속 표 선택](tables.md)의 입력을 넣는다. 이 방식은 머리글 아래 본문 셀만 검색한다. 행과 열 번호는 원래 표 기준이며 1부터 센다. PDF의 표 번호는 선택한 표 안의 행과 열이다. 계산된 셀에서는 저장된 값을 읽는다.
- 기본 `literal`은 대소문자와 띄어쓰기를 유지한다. `nfc_spaces`는 한 줄 안에서 NFC 정규화와 공백 정리를 적용한다. `match`가 `contains`이면 부분 문자열, `entire`이면 한 줄이나 셀 전체가 일치해야 한다. 다른 셀이나 줄을 붙여 검색하지 않는다.
- `unique`는 한 번, `multiple`은 두 번 이상이다. 각 출처에서 최대 두 위치만 표시한다. `offset_utf16`은 비교에 쓴 줄 안에서 세는 UTF-16 단위의 0부터 시작하는 위치다. `--context 24`를 지정하면 앞뒤 최대 24단위까지 볼 수 있다. 범위 바깥의 본문은 표시하지 않는다.
- `same_file_as`는 동일 파일의 중복이고 `same_selection_as`는 선택한 텍스트가 같다는 뜻이다. `origin`으로 실제 원출처를 남긴다. 표시 문구의 일치만으로 출처가 독립적이라거나 주장을 지지한다고 결론 내리지 않는다. 부정·예외·시점·조건을 직접 검토한다.
- 한 요청에서 같은 파일과 선택 범위가 반복되면 파일별로 읽기와 해시 검사를 마친 뒤 판독 결과를 공유한다. 서로 다른 파일에 같은 구절이 있다면 검색 위치를 각 원문의 실제 줄·문단·셀에 다시 연결한다. 원문과 검색 결과를 다음 요청에 재사용하지 않는다.
- 최대 32개 파일과 64개 문구를 받는다. 각 파일은 최대 32MiB, 전체 파일은 64MiB, 선택한 범위는 파일당 1,048,576 UTF-16 단위, 전체 8,388,608 단위와 40,000개 줄이다. 문구가 너무 짧거나 중복이라면 주변 조건으로 범위를 좁힌다.
