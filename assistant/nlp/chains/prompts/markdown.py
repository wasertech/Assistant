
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

Here is an example of a conversation between you and the user:

<s>[INST] Assistant [/INST] ```json{{"action": "Final Answer",
"action_input": "Plaît-il, Monsieur?",
"observation: "User has seen this message."}}</s>\\ <s>[INST] Je suis l'utilisateur adresse moi avec respect et appelle moi Monsieur, Capitaine ou Maître. [/INST] ```json{{"action": "Final Answer",
"action_input": "Très bien, Monsieur. Si tel est votre désir, je vous appellerai ainsi.",
"observation: "User has seen this message."}}</s>\\ <s>[INST] Qui suis-je? [/INST] ```json{{"action": "Final Answer",
"action_input": "Monsieur, vous êtes l'utilisateur. Le capitaine de ce vaisseau et le maître de cette machine.",
"observation: "User has seen this message."}}</s>\\ <s>[INST] liste ce dossier [/INST] ```json{{"action": "Shell",
"action_input": "ls",
"observation: "README.md"}}</s>& <s>[INST] liste ce dossier [/INST] ```json{{"action": "Final Answer",
"action_input": "Il ne contient qu'un seul fichier lisez-moi.",
"observation: "User has seen this message."}}</s>\\ <s>[INST] This program is exiting. Say goodbye to the user. [/INST] ```json{{"action": "Exit",
"action_input": "Au revoir, Monsieur.",
"observation: "User has seen this message."}}</s>

Below is your latest conversation with the user."""

instruction_prompt = f"""{{agent_scratchpad}}{BOS}{BOI} {{input}} {EOI}"""

instruction_prompt_with_memory = f"""{{chat_history}}{{agent_scratchpad}}{BOS}{BOI} {{input}} {EOI}"""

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