"""Navigation callbacks run before Streamlit creates the next page's widgets."""
import streamlit as st
import research as r


def chat(name, code, day, tid):
    ctx = st.session_state.get('research')
    if ctx and ctx['name'] == name:
        r.change(ctx, code=code, day=day, tid=tid)
    else:
        st.session_state.research = r.start(name, code, day, tid)
    st.session_state.chat_scope = '历史回放'
    st.session_state.page = '投研问答'


def replay(name, code, day, tid):
    for key, value in dict(run=name, company=code, day=day, task=tid).items():
        st.session_state['saved_' + key] = value
    st.session_state.track_view = '真实案例回放'
    st.session_state.page = '历史回测'
