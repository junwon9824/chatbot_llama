# -*- coding: utf-8 -*-
# Resolve sqlite3 version issue by forcing pysqlite3 load
import sys
import os

# Set environment variable for chromadb to ignore sqlite version check
os.environ['SQLITE_IGNORE_SQLITE_VERSION_CHECK'] = '1'

try:
    import pysqlite3
    sys.modules['sqlite3'] = pysqlite3 
except ImportError:
    print("WARNING: 'pysqlite3-binary' not found. Falling back to system's default sqlite3. This may cause issues with ChromaDB.")

import streamlit as st
from langchain_community.embeddings import SentenceTransformerEmbeddings
from langchain_chroma import Chroma
from langchain_community.llms import Ollama
from langchain.prompts import PromptTemplate
from langchain.chains import RetrievalQA

# --- Configuration ---
PERSIST_DIRECTORY = "/home/appuser/app/data/chroma_db_store"
OLLAMA_BASE_URL = "http://ollama-server:11434" # Ollama 컨테이너 주소
# LLM_MODEL = "llama3:8b-instruct-q4_K_M" # 사용할 Llama 3 모델 (Ollama에 다운로드된 모델)
LLM_MODEL = "llama3:8b"  # 설치된 모델 태그에 맞춰 조정

# Streamlit UI
st.set_page_config(page_title="GitLab 내부 문서 챗봇", layout="centered")
st.title("👨‍💻 GitLab 내부 문서 챗봇")


# --- Prompt (한국어 강제) ---
template = """
당신은 GitLab 내부 문서 기반의 지식 어시스턴트입니다.
- 반드시 한국어(존댓말)로 간결하고 정확하게 답변하세요.
- 아래 컨텍스트에 근거해서만 답변하세요. 모르면 모른다고 말씀하세요.
- 고유명사/코드/명령어는 원문 표기를 유지하세요.

[컨텍스트]
{context}

[질문]
{question}

[답변]
"""
PROMPT = PromptTemplate(template=template, input_variables=["context", "question"])


# --- Initialize Session State for Chat History ---
if "messages" not in st.session_state:
    st.session_state.messages = []
if "qa_chain" not in st.session_state:
    st.session_state.qa_chain = None

# --- Custom Prompt Template for Llama 3 ---
# Llama 3 모델에 맞게 프롬프트 템플릿 조정
template = """
You are a helpful assistant for GitLab internal documents.
Answer the question based ONLY on the following context. If you don't know the answer, just say you don't know. DO NOT try to make up an answer.

Context:
{context}

Question: {question}
Answer:
"""
PROMPT = PromptTemplate(
    template=template, input_variables=["context", "question"]
)

# --- Initialize QA Chain (Cached to prevent re-initialization) ---
@st.cache_resource
def initialize_qa_chain():
    st.write("챗봇 로딩 중... (최초 로딩에 시간이 걸릴 수 있습니다)")
    try:
        # Load embedding model
        embeddings = SentenceTransformerEmbeddings(model_name="all-MiniLM-L6-v2")

        # Load existing vector database
        vectordb = Chroma(persist_directory=PERSIST_DIRECTORY, embedding_function=embeddings,
		    collection_name="gitlab_docs"

		)
        
        # Initialize Ollama LLM
        llm = Ollama(base_url=OLLAMA_BASE_URL, model=LLM_MODEL)

        # Create QA chain
        qa_chain = RetrievalQA.from_chain_type(
            llm=llm,
            chain_type="stuff", # Simple stuffing of context into prompt
            retriever=vectordb.as_retriever(search_kwargs={"k": 3}), # Retrieve top 3 relevant chunks
            return_source_documents=True, # Return sources for verification
            chain_type_kwargs={"prompt": PROMPT} # Apply custom prompt
        )
        st.success("챗봇 로딩 완료!")
        return qa_chain
    except Exception as e:
        st.error(f"챗봇 로딩 중 오류 발생: {e}. Ollama 서버와 벡터 DB 경로를 확인하세요.")
        return None

if st.session_state.qa_chain is None:
    st.session_state.qa_chain = initialize_qa_chain()

# --- Display Chat Messages from History ---
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

# --- User Input ---
if prompt := st.chat_input("GitLab 내부 문서에 대해 질문하세요..."):
    # Add user message to chat history
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    # Get response from QA chain
    with st.chat_message("assistant"):
        message_placeholder = st.empty()
        full_response = ""
        
        if st.session_state.qa_chain:
            try:
                response = st.session_state.qa_chain.invoke({"query": prompt}) # Use invoke for LCEL
                full_response = response.get("result", "답변을 생성할 수 없습니다.")
                
                # Optionally display source documents
                if "source_documents" in response and response["source_documents"]:
                    sources = "\n\n**참고 문서:**\n"
                    for doc in response["source_documents"]:
                        sources += f"- {doc.metadata.get('source', 'Unknown source')}\n"
                    full_response += sources

            except Exception as e:
                full_response = f"질의 처리 중 오류 발생: {e}"
        else:
            full_response = "챗봇이 아직 로딩되지 않았거나 오류가 발생했습니다."

        message_placeholder.markdown(full_response)
        st.session_state.messages.append({"role": "assistant", "content": full_response})

