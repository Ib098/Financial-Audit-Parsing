import os
import pandas as pd
import plotly.express as px
import requests
import streamlit as st

# Lê a URL da rede do Docker ('http://api:8000') ou mantém localhost fora do container
API_BASE_URL = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")
REQUEST_TIMEOUT = (5, 30)

st.set_page_config(page_title="Financial Audit Dashboard", layout="wide", page_icon="📊")

st.title("📊 Financial Audit & Parsing Engine")
st.caption("Plataforma de Auditoria Financeira e Detecção de Anomalias")

st.sidebar.header("Painel de Controle")
uploaded_file = st.sidebar.file_uploader("Selecione o relatório (.txt ou .csv)", type=["txt", "csv"])


def _extract_error_detail(response: requests.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict) and payload.get("detail"):
            return str(payload["detail"])
    except ValueError:
        pass
    return f"HTTP {response.status_code}: {response.text[:300] or 'Erro inesperado'}"


def _build_full_url(relative_or_abs_url: str) -> str:
    if relative_or_abs_url.startswith(("http://", "https://")):
        return relative_or_abs_url
    return f"{API_BASE_URL}/{relative_or_abs_url.lstrip('/')}"


if uploaded_file is not None:
    file_signature = f"{uploaded_file.name}:{uploaded_file.size}"
    if st.session_state.get("audit_file_signature") != file_signature:
        st.session_state.pop("audit_result", None)
        st.session_state.pop("excel_bytes", None)
        st.session_state.pop("excel_error", None)
        st.session_state["audit_file_signature"] = file_signature

    if st.sidebar.button("🚀 Processar e Auditar", width="stretch"):
        files = {"file": (uploaded_file.name, uploaded_file.getvalue())}

        with st.spinner("Conectando à API REST e auditando lançamentos..."):
            try:
                response = requests.post(
                    f"{API_BASE_URL}/api/v1/audit/process",
                    files=files,
                    timeout=REQUEST_TIMEOUT,
                )

                if response.status_code == 200:
                    try:
                        result = response.json()
                    except ValueError:
                        st.error("A API retornou uma resposta inválida (não-JSON).")
                        st.session_state.pop("audit_result", None)
                        st.session_state.pop("excel_bytes", None)
                    else:
                        st.session_state["audit_result"] = result
                        st.session_state.pop("excel_bytes", None)
                        st.session_state.pop("excel_error", None)

                        excel_report_url = result.get("excel_report_url")
                        excel_filename = result.get("excel_filename")
                        if excel_report_url and excel_filename:
                            try:
                                dl_response = requests.get(
                                    _build_full_url(excel_report_url),
                                    timeout=REQUEST_TIMEOUT,
                                )
                                if dl_response.status_code == 200:
                                    st.session_state["excel_bytes"] = dl_response.content
                                else:
                                    st.session_state["excel_error"] = _extract_error_detail(dl_response)
                            except requests.RequestException as exc:
                                st.session_state["excel_error"] = f"Falha ao baixar Excel: {exc}"
                else:
                    st.session_state.pop("audit_result", None)
                    st.session_state.pop("excel_bytes", None)
                    st.error(f"Erro na API: {_extract_error_detail(response)}")

            except requests.RequestException as exc:
                st.session_state.pop("audit_result", None)
                st.session_state.pop("excel_bytes", None)
                st.error(f"⚠️ Falha de comunicação com a API em `{API_BASE_URL}`: {exc}")

    result = st.session_state.get("audit_result")
    if result is not None:
        records = result.get("data") or []
        if not records:
            st.error(
                "❌ O arquivo foi processado, mas nenhum registro válido pôde ser extraído. "
                "Verifique a estrutura, o delimitador ou se o formato é legível."
            )
        else:
            df = pd.DataFrame(records)
            if "anomalies" in df.columns:
                df["anomalies_display"] = df["anomalies"].apply(
                    lambda val: "; ".join(val) if isinstance(val, list) and val else ("OK" if isinstance(val, list) else str(val))
                )
            else:
                df["anomalies_display"] = "OK"

            # Desambigua IDs duplicados para evitar empilhamento indevido no gráfico de barras
            if "line_number" in df.columns:
                df["tx_label"] = df["id"].astype(str) + " (#" + df["line_number"].astype(str) + ")"
            else:
                df["tx_label"] = df["id"].astype(str) + " (#" + (df.index + 1).astype(str) + ")"

            st.success(f"Arquivo `{result.get('filename', uploaded_file.name)}` processado com sucesso!")

            flagged_mask = df["is_flagged"].astype(bool)
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Transações Processadas", result.get("total_records", len(df)))
            col2.metric("Sinalizadas (Flagged)", int(flagged_mask.sum()), delta_color="inverse")
            col3.metric("Anomalias Críticas", int((df["severity"] == "CRITICAL").sum()), delta_color="inverse")
            col4.metric("Volume em Risco (R$)", f"R$ {df.loc[flagged_mask, 'amount'].abs().sum():,.2f}")

            st.markdown("---")

            c1, c2 = st.columns(2)
            color_map = {"INFO": "#2ecc71", "WARNING": "#f1c40f", "CRITICAL": "#e74c3c"}

            with c1:
                st.subheader("Distribuição de Severidade")
                fig_pie = px.pie(
                    df,
                    names="severity",
                    color="severity",
                    color_discrete_map=color_map,
                )
                st.plotly_chart(fig_pie, width="stretch")

            with c2:
                st.subheader("Análise de Valores Monetários")
                fig_bar = px.bar(
                    df,
                    x="tx_label",
                    y="amount",
                    color="severity",
                    hover_data=["id", "description", "anomalies_display"],
                    color_discrete_map=color_map,
                )
                fig_bar.update_xaxes(title="Transação (ID / Linha)")
                st.plotly_chart(fig_bar, width="stretch")

            st.markdown("---")
            excel_bytes = st.session_state.get("excel_bytes")
            excel_name = result.get("excel_filename")
            excel_error = st.session_state.get("excel_error")

            if excel_bytes and excel_name:
                st.download_button(
                    label="📥 Baixar Relatório Executivo Formatado (.xlsx)",
                    data=excel_bytes,
                    file_name=excel_name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    width="stretch",
                )
            elif excel_error:
                st.warning(f"Relatório Excel indisponível: {excel_error}")

            st.subheader("Detalhamento dos Registros Auditados")
            display_df = df.drop(columns=["tx_label"]).copy()
            display_df["anomalies"] = display_df["anomalies_display"]
            display_df = display_df.drop(columns=["anomalies_display"])
            st.dataframe(display_df, width="stretch")
else:
    st.session_state.pop("audit_result", None)
    st.session_state.pop("excel_bytes", None)
    st.session_state.pop("excel_error", None)
    st.session_state.pop("audit_file_signature", None)
    st.info("👈 Faça o upload de um arquivo `.txt` ou `.csv` na barra lateral para iniciar a análise.")
