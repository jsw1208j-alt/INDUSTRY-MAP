// 이 사이트가 어느 판인지 정한다. 모든 화면(index·map·company)이 맨 먼저 읽는다.
//
//   개인판 (지금 앱, industry-map-drab.vercel.app)
//     저장소에 있는 이 파일 그대로 쓴다. 구글 뉴스로 모은 data/news.json 을 보여 준다.
//     구글 뉴스 RSS 는 개인적·비상업적 이용만 맞으므로 개인판은 주소를 퍼뜨리지 않는다.
//
//   출시판 (공개용)
//     build_public.mjs 가 public/edition.js 를 출시판 설정으로 바꿔 쓴다.
//     이 파일을 직접 고칠 필요는 없다.
window.EDITION = {
  id: "personal",
  news: "data/news.json",
  // 4시간 팩트 요약 (digest.py). 구글 뉴스 재료라 개인판에만 있다. 출시판 설정에는 이 줄이 없다.
  digest: "data/digest.json"
};
