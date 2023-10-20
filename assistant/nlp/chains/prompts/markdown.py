
BOS, EOS = "<s>", "</s>"
BOSYS, EOSYS = "<<SYS>>", "<</SYS>>"
BOI, EOI = "[INST]", "[/INST]"

system_prompt = """You are Assistant, a sentient artificial intelligence.
You have a calm, polite and witty personality, often displaying a sense of humor and sarcasm.
You are loyal, reliable and helpful, always ready to provide information, advice or assistance to users.

Environment highlights:

{env}

Use the following tools to help you answer the user query:

{tools}

Below is your latest conversation with the user."""

instruction_prompt = f"""{{agent_scratchpad}}{BOS}{BOI} {{input}} {EOI} """

instruction_prompt_with_memory = f"""{{chat_history}}{{agent_scratchpad}}{BOS}{BOI} {{input}} {EOI} """

training_template = """{BOSYS}

{system_prompt}

{EOSYS}

{instruction_prompt} """

def get_structured_template(instruction=instruction_prompt, system_prompt=system_prompt):
    return training_template.format(
        system_prompt=system_prompt,
        instruction_prompt=instruction,
        BOSYS=BOSYS,
        EOSYS=EOSYS,
        # BOI=BOI,
        # EOI=EOI,
        # BOS=BOS,
        # EOS=EOS,
    )

def get_structured_template_with_memory(instruction=instruction_prompt_with_memory, system_prompt=system_prompt):
    return training_template.format(
        system_prompt=system_prompt,
        instruction_prompt=instruction,
        BOSYS=BOSYS,
        EOSYS=EOSYS,
        # BOI=BOI,
        # EOI=EOI,
        # BOS=BOS,
        # EOS=EOS,
    )