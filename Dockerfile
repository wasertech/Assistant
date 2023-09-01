FROM python:3.9

WORKDIR /assistant

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

CMD ["python", "-m", "assistant.as_service"]
