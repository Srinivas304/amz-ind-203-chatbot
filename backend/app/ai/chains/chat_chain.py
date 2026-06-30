from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from ..llm import llm

chat_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            """You are a helpful assistant. Keep responses concise and accurate.
Follow any explicit format instruction in the user message exactly.
Use conversation history for reference and user memory when it contains relevant facts.""",
        ),
        (
            "human",
            "User fact memory:\n{memory}\n\nConversation history:\n{history}\n\nUser message:\n{message}",
        ),
    ]
)

chat_chain = chat_prompt | llm | StrOutputParser()
