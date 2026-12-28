"""Cicada-inspired, light sage styling for LogicLens Streamlit views."""

APP_CSS = """
:root {
  --sage-frame: #dce3d8;
  --sidebar: #f0f2ed;
  --paper: #ffffff;
  --forest: #315b3e;
  --forest-dark: #244a31;
  --ink: #202a22;
  --text-secondary: #515e52;
  --line: #dce2d9;
}

.stApp {
  background: var(--sage-frame);
  color: var(--ink);
  font-family: Inter, "Segoe UI", Arial, sans-serif;
}
[data-testid="stAppViewContainer"] { background: var(--sage-frame); }
[data-testid="stHeader"] { background: transparent; height: .7rem; }
section[data-testid="stSidebar"] {
  width: 250px !important; min-width: 250px !important; max-width: 250px !important;
  background: var(--sidebar); border-right: 1px solid #d5ddd3;
}
section[data-testid="stSidebar"] > div:first-child { padding: .35rem .9rem .75rem; }
section[data-testid="stSidebar"] [data-testid="stSidebarContent"] { background: var(--sidebar); }
section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] {
  height: 0 !important; min-height: 0 !important; padding: 0 !important; overflow: hidden;
}
section[data-testid="stSidebar"] [data-testid="stLogoSpacer"] { display: none !important; height: 0 !important; }
main[data-testid="stMain"] { background: transparent; }
main[data-testid="stMain"] > div.block-container {
  box-sizing: border-box; max-width: none; min-height: calc(100vh - 1.6rem);
  margin: .8rem .9rem .8rem .15rem; padding: 1rem 1.65rem 1.1rem;
  border: 1px solid #e4e8e1; border-radius: 1.25rem; background: var(--paper);
  box-shadow: 0 12px 34px rgba(45, 62, 45, .055);
}
h1, h2, h3, p, label { color: var(--ink); }
[data-testid="stCaptionContainer"] { color: var(--text-secondary); }
[data-testid="stSidebar"] [data-testid="stImage"] { margin: .05rem auto .08rem; }
[data-testid="stSidebar"] [data-testid="stImage"] img { display: block; max-width: 100%; height: auto; object-fit: contain; object-position: center; }
.brand-lockup { padding: 0 .12rem .55rem; text-align: center; }
.brand-lockup small { display: block; margin-top: .02rem; color: #5b695c; font-size: .53rem; font-weight: 680; letter-spacing: .14em; }
.sidebar-section-label { margin: .9rem .22rem .34rem; color: #617061; font-size: .59rem; font-weight: 760; letter-spacing: .13em; }

/* Project selector uses Streamlit's current React Aria combo-box markup. */
section[data-testid="stSidebar"] [data-testid="stSelectbox"] div[role="group"] {
  min-height: 2.18rem; border: 1px solid #d5ddd3 !important; border-radius: .6rem !important;
  background: #fafbf8 !important; color: #27372b !important;
}
section[data-testid="stSidebar"] [data-testid="stSelectbox"] input[role="combobox"] {
  background: transparent !important; color: #27372b !important; caret-color: #315b3e;
}
section[data-testid="stSidebar"] [data-testid="stSelectbox"] input[role="combobox"]::placeholder { color: #657166 !important; opacity: 1; }
section[data-testid="stSidebar"] [data-testid="stSelectbox"] button svg { color: #435644 !important; fill: #435644 !important; }
section[data-testid="stSidebar"] [role="radiogroup"] { gap: .12rem; }
section[data-testid="stSidebar"] label[data-testid="stRadioOption"] {
  min-height: 2.08rem; margin: 0; padding: .32rem .58rem;
  border: 1px solid transparent; border-radius: .56rem;
  color: #354439; font-size: .78rem; font-weight: 570;
  transition: background .12s ease, border-color .12s ease;
}
section[data-testid="stSidebar"] label[data-testid="stRadioOption"]:hover {
  background: #f8faf6; border-color: #dbe2d8;
}
section[data-testid="stSidebar"] label[data-testid="stRadioOption"][data-selected="true"] {
  background: #e0e8de; border-color: #cad7c8; color: var(--forest-dark); font-weight: 700;
}
section[data-testid="stSidebar"] label[data-testid="stRadioOption"] > div > div:first-child { display: none !important; }
section[data-testid="stSidebar"] label[data-testid="stRadioOption"] [data-testid="stMarkdownContainer"] p {
  margin: 0; color: inherit !important; font-size: inherit; font-weight: inherit;
}
.file-group-title { margin: .5rem .18rem .22rem; color: #465547; font-size: .69rem; font-weight: 690; }
.file-group-spaced { margin-top: .7rem; }
.file-row { display: flex; align-items: center; gap: .36rem; min-width: 0; padding: .19rem .12rem; }
.file-row code { overflow: hidden; color: #29362b; font-size: .68rem; text-overflow: ellipsis; white-space: nowrap; }
.file-type {
  display: inline-flex; flex: 0 0 1.62rem; justify-content: center; padding: .08rem .12rem;
  border: 1px solid #c8d4c6; border-radius: .24rem; background: #fafcf8;
  color: #31533a; font-size: .46rem; font-weight: 800;
}
.file-type-muted { border-color: #d7ddd4; color: #586557; }
.file-empty { padding: .16rem .12rem; color: #647064; font-size: .67rem; }
.sidebar-note { margin: .75rem .1rem 0; padding-top: .55rem; border-top: 1px solid #d6ddd4; color: #586658; font-size: .62rem; line-height: 1.4; }

.top-project { display: flex; align-items: center; gap: .48rem; min-height: 2rem; white-space: nowrap; }
.top-project-label { color: #697469; font-size: .56rem; font-weight: 760; letter-spacing: .12em; }
.top-project strong { overflow: hidden; max-width: 15rem; color: #27342a; font-size: .83rem; text-overflow: ellipsis; }
.top-page { color: #697469; font-size: .73rem; }
.tool-statuses { display: flex; align-items: center; justify-content: flex-end; gap: .35rem; min-height: 1.9rem; }
.tool-status { display: inline-flex; align-items: center; gap: .3rem; padding: .24rem .45rem; border: 1px solid #dce2d9; border-radius: 999px; background: #fbfcfa; color: #354439; font-size: .61rem; font-weight: 670; white-space: nowrap; }
.tool-status i { width: .36rem; height: .36rem; border-radius: 50%; background: #a26a37; }
.tool-status.ready i { background: #4b8755; }
.top-rule { height: 1px; margin: .12rem 0 .55rem; background: #e5e9e3; }
.welcome-block { max-width: 54rem; margin: 1.3rem auto 1.15rem; text-align: center; }
.welcome-block h1 { margin: 0 0 .38rem; color: #27382b; font-size: clamp(1.45rem, 2.3vw, 2rem); font-weight: 700; letter-spacing: -.045em; }
.welcome-block p { margin: 0 auto; max-width: 42rem; color: #586559; font-size: .88rem; line-height: 1.5; }
.composer-title { color: #26352a; font-size: 1rem; font-weight: 710; letter-spacing: -.02em; }
.composer-subtitle { margin: .18rem 0 .95rem; color: #5a675b; font-size: .75rem; }
.upload-kind { display: flex; align-items: center; gap: .55rem; margin: .05rem 0 .48rem; }
.upload-kind-badge { display: grid; place-items: center; width: 1.78rem; height: 1.78rem; border: 1px solid #cbd9c8; border-radius: .48rem; background: #edf3eb; color: #315b3e; font-size: .54rem; font-weight: 800; }
.upload-kind-bench { background: #f3f3ed; border-color: #dadfd2; color: #596748; }
.upload-kind strong { display: block; color: #2a392d; font-size: .75rem; }
.upload-kind small { display: block; margin-top: .07rem; color: #586559; font-size: .62rem; }
.action-caption { margin: .7rem 0 .4rem; color: #596659; font-size: .68rem; }
.panel-heading { margin: 0 0 .55rem; color: #59685b; font-size: .58rem; font-weight: 790; letter-spacing: .13em; }
.empty-card { display: flex; flex-direction: column; gap: .25rem; margin: .65rem 0; padding: .75rem .85rem; border: 1px dashed #c9d4c7; border-radius: .62rem; background: #fafbf8; }
.empty-card strong { color: #2d3c30; font-size: .78rem; }
.empty-card span, .compact-empty { color: #586559; font-size: .72rem; line-height: 1.4; }
.compact-empty { padding: .28rem 0; }
.footer-note { margin-top: .8rem; padding-top: .46rem; border-top: 1px solid #e6eae4; color: #687468; font-size: .61rem; }
.assistant-placeholder { display: flex; align-items: flex-start; gap: .7rem; max-width: 48rem; margin: .7rem auto; padding: .95rem 1rem; border: 1px solid var(--line); border-radius: .8rem; background: #fbfcfa; }
.assistant-badge { display: grid; place-items: center; flex: 0 0 1.8rem; height: 1.8rem; border: 1px solid #d2dece; border-radius: .5rem; background: #edf3eb; color: var(--forest); font-size: .58rem; font-weight: 800; }
.assistant-placeholder p { margin: .25rem 0; color: #566257; font-size: .74rem; }
.assistant-placeholder small { color: #596659; font-size: .66rem; }

/* Rounded native widgets with readable contrast in the light theme. */
div[data-testid="stVerticalBlockBorderWrapper"] {
  max-width: 58rem; margin-left: auto; margin-right: auto;
  border: 1px solid #dfe5dd !important; border-radius: .82rem !important;
  background: var(--paper); box-shadow: 0 5px 18px rgba(45, 62, 45, .035);
}
div[data-testid="stVerticalBlockBorderWrapper"] > div { padding: .8rem .9rem; }
div[data-testid="stMetric"] { padding: .58rem .72rem; border: 1px solid #dfe5dd; border-radius: .58rem; background: #fafbf9; }
div[data-testid="stMetric"] label { color: #566357; font-size: .65rem; }
div[data-testid="stMetric"] [data-testid="stMetricValue"] { color: #294c33; font-size: 1rem; }
div.stButton > button { min-height: 2.25rem; border: 1px solid #c4d0c1; border-radius: .55rem; background: #f8faf7; color: #28422e; font-size: .74rem; font-weight: 690; }
div.stButton > button p { margin: 0; color: inherit !important; }
div.stButton > button:disabled {
  border-color: #d0d9cd !important; background: #edf1ea !important;
  color: #536254 !important; opacity: 1 !important; cursor: not-allowed;
}
div.stButton > button:disabled p { color: #536254 !important; }
div.stButton > button[kind="primary"] { border-color: var(--forest); background: var(--forest); color: #fff; }
div.stButton > button[kind="primary"]:disabled {
  border-color: #cbd8c8 !important; background: #e5ece2 !important;
  color: #435745 !important; opacity: 1 !important;
}
div.stButton > button[kind="primary"]:disabled p { color: #435745 !important; }
div.stButton > button:hover { border-color: var(--forest-dark); color: var(--forest-dark); }
div.stButton > button[kind="primary"]:hover { background: var(--forest-dark); color: #fff; }
/* Streamlit's uploader has its own secondary BaseButton outside stButton. */
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] {
  display: flex; flex-direction: row; align-items: center; justify-content: center;
  gap: .55rem; box-sizing: border-box; width: 100%; height: 6rem; min-height: 6rem;
  padding: .55rem .7rem; border: 1px dashed #b8c8b5; border-radius: .58rem;
  background: #f8faf7; transition: border-color .14s ease, background-color .14s ease;
}
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] > span { flex: 0 0 auto; }
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzoneInstructions"] {
  display: flex; flex: 0 1 auto; align-items: center; justify-content: center;
  min-width: 0; margin: 0 !important; text-align: center; line-height: 1.3;
}
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzoneInstructions"] > div { margin: 0 !important; }
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"]:hover {
  border-color: #91a98e; background: #f2f6f0;
}
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button[data-testid^="stBaseButton"],
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button[kind] {
  min-height: 2rem; padding: .35rem .78rem; border: 1px solid #315b3e !important;
  border-radius: .5rem !important; background: #315b3e !important;
  color: #fff !important; font-size: .72rem; font-weight: 690;
  box-shadow: 0 1px 2px rgba(29, 67, 45, .12);
  transition: background-color .14s ease, border-color .14s ease, box-shadow .14s ease;
}
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button[data-testid^="stBaseButton"]:hover,
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button[kind]:hover {
  border-color: #244a31 !important; background: #244a31 !important;
  color: #fff !important; box-shadow: 0 2px 5px rgba(29, 67, 45, .2);
}
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button[data-testid^="stBaseButton"]:focus-visible,
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button[kind]:focus-visible {
  outline: 3px solid #9eb99a !important; outline-offset: 2px;
  border-color: #244a31 !important; background: #244a31 !important; color: #fff !important;
}
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button[data-testid^="stBaseButton"] p,
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button[kind] p,
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] button span {
  color: #fff !important;
}
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzoneInstructions"],
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzoneInstructions"] p,
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzoneInstructions"] small,
div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzoneInstructions"] span {
  color: #465548 !important;
}
div[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"],
div[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] p,
div[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] small,
div[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] span {
  color: #354638 !important;
}
div[data-testid="stExpander"] { max-width: 58rem; margin: .6rem auto 0; border: 1px solid #dfe5dd; border-radius: .62rem; background: #fbfcfa; }
div[data-testid="stExpander"] summary { color: #304335; font-size: .76rem; font-weight: 660; }
input, textarea, [data-baseweb="select"] > div { border-color: #c5cec2 !important; border-radius: .45rem !important; }
input:focus, textarea:focus { border-color: var(--forest) !important; box-shadow: 0 0 0 1px var(--forest) !important; }
[data-testid="stAlert"] { border-radius: .58rem; }
[data-testid="stSkillsNudge"] { display: none !important; }
pre, code { border-radius: .45rem !important; }

@media (max-width: 1000px) {
  section[data-testid="stSidebar"] { width: 220px !important; min-width: 220px !important; max-width: 220px !important; }
  main[data-testid="stMain"] > div.block-container { margin-right: .55rem; padding-left: 1rem; padding-right: 1rem; }
}
@media (max-width: 760px) {
  section[data-testid="stSidebar"] { width: 190px !important; min-width: 190px !important; max-width: 190px !important; }
  main[data-testid="stMain"] > div.block-container { margin: .35rem; min-height: calc(100vh - .7rem); padding: .8rem .7rem; border-radius: .85rem; }
  .welcome-block { margin-top: .7rem; }
  .welcome-block p { font-size: .78rem; }
  .top-page, .top-project-label { display: none; }
  .tool-status { padding: .2rem .34rem; font-size: .55rem; }
  div[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"] {
    flex-direction: column; gap: .32rem; height: 6.4rem; min-height: 6.4rem; padding: .45rem .6rem;
  }
}
"""
