# 네덜란드 공공도서관 회원 2025 (전국·주·시군)

네덜란드 통계청(CBS)이 왕립도서관(KB)의 의뢰로 만든 맞춤표다. 시군(gemeente)마다 주민과 가구 가운데 공공도서관 회원이 얼마나 되는지, 나이·성별·출신·학업·소득·도서관까지의 거리로 나누어 보여 준다.

- 원천: CBS, "Tabellen gegevensverzameling bibliotheekleden 2025"(2026-03-06 발행)
- 원천 주소: https://www.cbs.nl/nl-nl/maatwerk/2026/10/tabellen-gegevensverzameling-bibliotheekleden-2025
- 엑셀: https://www.cbs.nl/-/media/_excel/2026/10/bibliotheekleden_nl_naar_provincie.xlsx
- 이용 조건: CC BY 4.0. 쓸 때 "Bron: CBS"를 적고, 표를 CSV로 옮긴 것임을 밝힌다.
- 수집일 2026-12-23, 기준일 2025-05-01

## 파일
| 파일 | 원본 시트 | 줄 수(머리글 뺌) | 칸 수 | 단위 |
|---|---|---|---|---|
| nl2025_personen.csv | Tabel_1 | 381 | 153 | 사람, % |
| nl2025_huishoudens.csv | Tabel_2 | 381 | 54 | 가구, %, km |
| index.csv | - | 2 | 10 | 파일 목록 |

글자는 UTF-8(BOM 있음)이다. 엑셀의 여러 줄 머리글을 ` | `로 이어 한 줄로 만들었다. 네덜란드어 칸 이름은 그대로이고, 뜻 없는 소제목 "Leeftijdsklasse beperkt"(간단한 나이 구분)만 뺐다. 숫자는 고치지 않았고, 빈 줄과 끝의 "Bron: CBS." 줄은 뺐다.

## 칸 뜻
| 원문 | 뜻 |
|---|---|
| Provincie / Gemeente | 주 / 시군. `Nederland`는 전국, `Totaal`은 합계 줄 |
| Werkgebied | `Werkgebied` = 자료를 낸 도서관 기관 115곳의 구역, `Geen werkgebied` = 그 구역 밖, `Totaal` = 둘을 합침 |
| Inwoners / Bibliotheekleden / Percentage Bibliotheekleden | 주민 수 / 도서관 회원 수 / 회원 비율(%. 17.5는 17.5%) |
| Huishoudens / ... met minimaal één bibliotheeklid | 가구 수 / 회원이 한 명이라도 있는 가구 수 |
| Leeftijdsklasse, Geslacht, Herkomst | 나이, 성별, 출신(본인이나 부모가 태어난 나라) |
| Leerlingen en studenten ... | 학생의 학교 종류(2024-10-01, `*`는 잠정) |
| Sociaaleconomische categorie ... | 주된 소득원(2023년 12월) |
| Gestandaardiseerd besteedbaar inkomen ... | 가구 크기를 맞춘 쓸 수 있는 소득의 구간(2023년) |
| Gemiddelde afstand tot ... autoroute / fietsroute | 도서관까지 평균 거리(km), 자동차 길 / 자전거 길. 2024년 값이며 원문이 "어림"이라고 밝힘 |

`(hoofd)vestigingen`은 본관·분관, `servicepunten`은 서비스 지점, `alle bibliotheeklocaties`는 작은 지점·찾아가는 곳·이동도서관 정류장까지다.

## 함정
1. **전국 회원 수가 아니다.** 도서관 기관 127곳 가운데 115곳만 쓸 수 있는 자료를 냈고, 빠진 곳을 어림해 채우지 않았다. 그래서 원문이 "실제보다 적다"고 밝힌다. 노르트홀란트·자위트홀란트·노르트브라반트·림뷔르흐 네 주에서 많이 빠졌다. 전국 비율 17.5%는 **115곳 구역의 주민 가운데** 비율이다.
2. **`Geen werkgebied` 시군 31곳(Amsterdam, Zoetermeer 등)의 회원 수를 그 시군의 값으로 쓰지 않는다.** 다른 지역 도서관에 가입한 사람만 센 수이고, 주민 수와 비율은 `.`이다. 견줄 때는 `Werkgebied` 줄만 쓴다.
3. `.`은 0이 아니라 "모름, 믿기 어려움, 비밀"이다. 10명(가구)보다 적으면 가린다.
4. 수를 10 단위로 맞추어서, 더하면 합계와 몇십씩 어긋난다.
5. `Gemeente`가 `Totaal`인 줄은 합계다. 시군을 더할 때 뺀다.
6. 회원은 실물 책을 빌리는 개인 회원이다. 체험 회원, 학교·시설의 단체 회원, 디지털 도서관만 쓰는 사람은 들지 않는다. 18세 미만은 대개 무료라서 비율이 높다(60%, 어른은 8%). 우리나라의 "회원 등록"과 정의가 다르니 비율을 바로 견주지 않는다.
7. 표마다 때가 다르다: 주민 2025-05-01, 회원은 대개 2025년 5월, 학업 2024-10, 소득 2023, 거리 2024, 가구 꼴 2023-01-01.
8. 시군 번호(CBS 코드)는 원문에 없다. 이름만으로 다른 표와 이을 때 `Middelburg (Z.)`처럼 괄호가 붙은 이름을 살핀다.
9. 원본 묶음의 도서관 기관별 표(zip, 동네 단위)는 싣지 않았다.
