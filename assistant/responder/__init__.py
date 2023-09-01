import torch
from langchain import HuggingFacePipeline, PromptTemplate, LLMChain
from transformers import AutoTokenizer, pipeline

class Responder:
    def __init__(
        self,
        language="en",
        model_name="tiiuae/falcon-7b-instruct",
        temperature=0.0,
        max_length=200,
        num_return_sequences=1,
        device_map="auto",
        top_k=10,
        pipeline_name="text-generation",
        trust_remote_code=True,
        do_sample=True
    ):
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.pipeline = pipeline(
            pipeline_name,
            model=model_name,
            tokenizer=self.tokenizer,
            torch_dtype=torch.bfloat16,
            trust_remote_code=trust_remote_code,
            device_map=device_map,
            max_length=max_length,
            do_sample=do_sample,
            top_k=top_k,
            num_return_sequences=num_return_sequences,
            eos_token_id=self.tokenizer.eos_token_id
        )
        self.llm = HuggingFacePipeline(pipeline=self.pipeline, model_kwargs={'temperature': temperature})

    def paraphrase_sentences(self, sentences, num_paraphrases=3):
        return self.llm.paraphrase(sentences, num_return_sequences=num_paraphrases)

    def generate_text(self, prompt, num_texts=3):
        return self.llm.generate_text(prompt, num_return_sequences=num_texts)

    def punctuate_sentences(self, sentences, num_punctuations=3):
        return self.llm.punctuate(sentences, num_return_sequences=num_punctuations)

    def answer_from_context(self, context, question, num_answers=3):
        return self.llm.answer_from_context(context, question, num_return_sequences=num_answers)

    def generate_from_prompt(self, template, question, num_responses=3):
        prompt = PromptTemplate(template=template, input_variables=["question"])
        llm_chain = LLMChain(prompt=prompt, llm=self.llm)

        return llm_chain.run(question, num_return_sequences=num_responses)

    def set_temperature(self, temperature):
        self.llm.model_kwargs['temperature'] = temperature

    def set_max_length(self, max_length):
        self.pipeline.model.config.max_length = max_length
