"""Sign-in and the administrator’s account-management screens."""
import os
from pathlib import Path

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from auth import AccountStore, ROLES


def configuration(key):
    value = os.environ.get(key)
    if value:
        return value
    try:
        return st.secrets.get(key)
    except StreamlitSecretNotFoundError:
        return None


@st.cache_resource
def account_store(path):
    store = AccountStore(path)
    store.initialize(configuration('AUM_ADMIN_EMAIL'), configuration('AUM_ADMIN_PASSWORD'))
    return store


def sign_out():
    st.session_state.clear()


def require_account(base):
    path = Path(configuration('AUM_ACCOUNTS_DB') or base / 'accounts.sqlite')
    store = account_store(str(path.resolve()))
    identity = st.session_state.get('identity')
    account = store.identity(identity)
    if account:
        return store, account
    if identity:
        sign_out()

    _, centre, _ = st.columns([1, 2, 1])
    with centre:
        st.title('AUM Campus Twin')
        st.caption('Campus energy and comfort · Phase 1')
        with st.form('sign_in', clear_on_submit=True, border=True):
            st.subheader('Sign in')
            email = st.text_input('Email', placeholder='name@example.com', max_chars=254)
            password = st.text_input('Password', type='password', max_chars=128)
            submitted = st.form_submit_button('Sign in', type='primary', width='stretch')
        if submitted:
            identity = store.authenticate(email, password)
            if identity:
                sign_out()
                st.session_state.identity = identity
                st.rerun()
            st.error('Sign-in failed. Check credentials or contact the administrator.')
        st.caption('All room readings and cooling results in this prototype are simulated.')
    st.stop()


def administration(store, identity):
    st.subheader('Administration')
    st.caption('Manage prototype access and review account changes.')
    accounts = store.accounts(identity)
    table = [{'Email': a['email'], 'Role': a['role'],
              'Status': 'Active' if a['active'] else 'Disabled'} for a in accounts]
    st.dataframe(table, hide_index=True, width='stretch')
    add, edit, audit = st.tabs(['Add account', 'Update account', 'Activity'])
    with add:
        with st.form('add_user', clear_on_submit=True):
            email = st.text_input('New account email', max_chars=254)
            role = st.selectbox('New account role', ROLES)
            password = st.text_input('Initial password', type='password', max_chars=128)
            if st.form_submit_button('Create account', type='primary'):
                try:
                    store.create_account(identity, email, role, password)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.session_state.admin_message = 'Account created.'
                    st.rerun()
    with edit:
        targets = {a['email']: a for a in accounts if a['email'] != identity[0]}
        if not targets:
            st.caption('Add another account to manage its access.')
        else:
            email = st.selectbox('Account to manage', list(targets))
            target = targets[email]
            with st.form('manage_user_' + email, clear_on_submit=True):
                role = st.selectbox('Account role', ROLES, index=ROLES.index(target['role']))
                active = st.checkbox('Account active', value=bool(target['active']))
                password = st.text_input('Reset password (optional)', type='password', max_chars=128)
                if st.form_submit_button('Save account changes', type='primary'):
                    try:
                        store.update_account(identity, email, role, active, password or None)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.session_state.admin_message = 'Account updated.'
                        st.rerun()
    with audit:
        activity = store.activity(identity)
        if activity:
            st.dataframe(activity, hide_index=True, width='stretch')
        else:
            st.caption('Account changes appear here.')
    if message := st.session_state.pop('admin_message', None):
        st.success(message)
