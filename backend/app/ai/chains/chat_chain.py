from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from app.ai.llm import llm

chat_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a helpful assistant. Keep responses concise and accurate.",
        ),
        (
            "human",
            "Conversation history:\n{history}\n\nUser message:\n{message}",
        ),
    ]
)

chat_chain = chat_prompt | llm | StrOutputParser()
