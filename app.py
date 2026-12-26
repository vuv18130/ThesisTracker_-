"""Standalone offline evidence replay. No dependencies or paid calls required."""
from pathlib import Path
import webbrowser
ROOT=Path(__file__).resolve().parent
DEMO=ROOT/"ThesisTracker_寒武纪离线证据回放.html"

def main():
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        in_streamlit=get_script_run_ctx(suppress_warning=True) is not None
    except ImportError:
        in_streamlit=False
    if not in_streamlit:
        print(DEMO)
        webbrowser.open(DEMO.as_uri())
        return
    import streamlit as st
    import streamlit.components.v1 as components
    st.set_page_config(page_title="ThesisTracker · 离线证据回放", layout="wide")
    html=DEMO.read_text("utf-8")
    st.download_button("下载单文件离线回放",html,DEMO.name,"text/html")
    components.html(html,height=1060,scrolling=True)

if __name__=="__main__":
    main()
