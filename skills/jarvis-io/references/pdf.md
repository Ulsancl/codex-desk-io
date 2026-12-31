# PDF에서 근거와 원본 그림 확인

두 출력본의 같은 쪽을 비교하거나 Word 조사 결과가 PDF에 반영됐는지 확인할 때는 [출력 대조](print-comparison.md)를 사용한다.

사용자가 열람을 허용한 신뢰할 수 있는 로컬 PDF에만 `scripts/pdf_reader.py`를 쓴다. 파일의 특정 페이지를 열어 실제 문구와 페이지 위치, 표와 도표를 확인한다. 로그인, 인터넷, Acrobat 설치나 앱 포커스가 필요 없다. 기본 PDF 읽기에는 Pillow와 pypdfium2를 사용한다. 한국어 스캔은 Windows OCR의 해당 언어를 사용한다.

## 처음 확인할 것

파일을 변경하지 않고 총 쪽수와 양식 유무만 확인할 수 있다. `$scripts`는 설치한 Jarvis IO의 `scripts` 절대 경로다.

```powershell
'{"info":true}' | python -I -B -X utf8 "$scripts/pdf_reader.py" sample.pdf -
```

한 번에 요청한 페이지 1~16개를 읽는다. 실제 PDF의 첫 페이지를 1로 센다. 인쇄된 쪽 번호와 다를 수 있다. 필요한 페이지와 근거만 지정한다. 아래 계획을 UTF-8 JSON으로 저장한다.

```json
{
  "dpi": 144,
  "pages": [
    {"page":1, "find":["월별 자료 확인"], "text":true, "limit":400,
     "regions":[{"id":"overview","preview":true,"max_edge":1200}]},
    {"page":3, "find":["자료 확인 417"], "ocr_if_empty":true, "lang":"ko"}
  ]
}
```

```powershell
python -I -B -X utf8 "$scripts/pdf_reader.py" sample.pdf pages.json --out-dir page-previews
```

미리보기가 있으면 새 출력 폴더를 지정한다. 모델에 이미지로 직접 전달할 수 있는 로컬 클라이언트에 한해 `--inline`을 쓸 수 있다. 미리보기가 없는 계획에서는 두 옵션 모두 생략한다. 반환 영역 정보와 이미지는 페이지 요청 순서대로 연결한다. 그림 번호는 모든 페이지를 합쳐 `preview.index`에서 0부터 센다.

## 근거 구분

- `text_source: pdf_layer`는 PDF 글자층이다. `find`는 대소문자를 구분하고 PDF 엔진의 검색 규칙을 적용한다. `hits`는 처음 두 일치 위치까지 나타낸다. `char_index`는 PDF 엔진의 문자 번호다. JSON 문자열의 위치로 해석하지 않는다. `text:true`일 때만 본문을 기본 2,000자, 최대 8,000자까지 반환한다.
- `pdf_rects`는 원본 PDF 좌표다. 위치가 필요한 경우 미리보기와 함께 조회해 `pixel_boxes`로 회전이 반영된 원본 렌더링에서 찾는다. 화면의 마우스 좌표로 사용하지 않는다. 빠른 본문 조회에서는 페이지를 이미지로 그리지 않는다.
- `ocr_if_empty:true`일 때만 텍스트가 없는 페이지에서 자동 OCR을 시도한다. `text_source: ocr`과 `match_mode: ocr_line`은 공백 정리 후 행 전체가 일치하는지 검사한 결과다. OCR이 지원되지 않으면 `ocr_unavailable`, 판정할 근거가 없으면 `unavailable` 또는 `incomplete`다. 검색 결과가 없다는 뜻으로 쓰지 않는다.
- 문서의 글자층이 가려졌거나 실제 그림과 다를 수 있다. 도표의 눈금·범례, 결재 표시, 표의 행·열은 반드시 원본 렌더링에서 대조한다. 작은 영역에 있는 그림 속 글자는 글자층이 있는 페이지에서도 `regions` 안의 `ocr:true`로 확인한다.
- 가림이 필요한 페이지는 [영역 판독](visual.md)에서 `masks`와 `regions`만 지정한다. `text`, `find`, `ocr_if_empty`를 같은 페이지 상위에 넣지 않는다. 이때 글자층 자체를 읽지 않는다. 영역 안의 문자 검증에는 마스킹된 이미지의 OCR만 쓴다.
- 암호화되거나 권한으로 보호된 파일은 열지 않는다. 주석과 상호작용 양식은 렌더에서 제외한다. 링크 실행, 파일 첨부 추출, 양식 제출은 지원하지 않는다. 양식 값 검증에는 별도의 적합한 문서 도구가 필요하다.
- 입력 최대 32 MiB, 문서 최대 10,000쪽, 렌더링 72~216 DPI, 한 페이지 16,777,216픽셀까지다. 한 요청에 미리보기 총 12개, 텍스트와 좌표 정보는 약 1 MiB까지다. 한도를 초과하면 요청 구간을 나눠 읽고 누락을 확인한다.
