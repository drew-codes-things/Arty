from pathlib import Path

ADAPTER_FOLDER, OPTIMIZER_FILE = "adapter", "optimizer.pt"
MOST_TOKENS = 4096
NOT_LEARNED = -100
RANK, SCALE = 16, 32
LEARNING_RATE = 1e-4
MOST_GRADIENT = 1.0
TOO_LONG = "it is longer than {most} tokens"
TEMPLATE_DIFFERS = "the model's chat template writes the call differently from how it asks for it"


class Unfit(ValueError):
    pass


def pieces_of(lesson: dict, tokens_of) -> list[tuple[list[int], list[int]]]:
    pieces, messages = [], lesson["messages"]
    for place, message in enumerate(messages):
        if message["role"] != "assistant":
            continue
        asked = tokens_of(messages[:place], lesson["tools"], True)
        whole = tokens_of(messages[:place + 1], lesson["tools"], False)
        if whole[:len(asked)] != asked or len(whole) == len(asked):
            raise Unfit(TEMPLATE_DIFFERS)
        if len(whole) > MOST_TOKENS:
            raise Unfit(TOO_LONG.format(most=MOST_TOKENS))
        pieces.append((whole, [NOT_LEARNED] * len(asked) + whole[len(asked):]))
    return pieces


class LoraTrainer:
    def __init__(self, folder: Path):
        import peft
        import torch
        import transformers

        self.torch, self.peft = torch, peft
        self.tokenizer = transformers.AutoTokenizer.from_pretrained(folder, local_files_only=True, trust_remote_code=False)
        model = transformers.AutoModelForCausalLM.from_pretrained(folder, dtype=torch.bfloat16, local_files_only=True, trust_remote_code=False,
                                                                  use_safetensors=True).to("cuda")
        model.config.use_cache = False
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
        self.model = peft.get_peft_model(model, peft.LoraConfig(r=RANK, lora_alpha=SCALE, lora_dropout=0.0, bias="none",
                                                                task_type="CAUSAL_LM", target_modules="all-linear"))
        self.model.train()
        self.learnable = [weight for weight in self.model.parameters() if weight.requires_grad]
        self.optimizer = torch.optim.AdamW(self.learnable, lr=LEARNING_RATE)
        self.pieces: dict = {}

    def tokens_of(self, messages: list, tools: list, asks: bool) -> list[int]:
        return list(self.tokenizer.apply_chat_template(messages, tools=tools, add_generation_prompt=asks, tokenize=True, return_dict=False,
                                                       enable_thinking=False))

    def unfit(self, lessons: list[dict]) -> dict[str, str]:
        reasons = {}
        for lesson in lessons:
            try:
                self.pieces[lesson["id"]] = pieces_of(lesson, self.tokens_of)
            except Unfit as reason:
                reasons[lesson["id"]] = str(reason)
        return reasons

    def learn(self, batch: list[dict]) -> float:
        pieces, total = [piece for lesson in batch for piece in self.pieces[lesson["id"]]], 0.0
        for tokens, wanted in pieces:
            loss = self.model(input_ids=self.torch.tensor([tokens], device="cuda"),
                              labels=self.torch.tensor([wanted], device="cuda")).loss / len(pieces)
            loss.backward()
            total += loss.item()
        self.torch.nn.utils.clip_grad_norm_(self.learnable, MOST_GRADIENT)
        self.optimizer.step()
        self.optimizer.zero_grad(set_to_none=True)
        return total

    def save(self, folder: Path) -> None:
        self.save_add_on(folder / ADAPTER_FOLDER)
        self.torch.save(self.optimizer.state_dict(), folder / OPTIMIZER_FILE)

    def restore(self, folder: Path) -> None:
        self.peft.set_peft_model_state_dict(self.model, self.peft.load_peft_weights(str(folder / ADAPTER_FOLDER)))
        self.optimizer.load_state_dict(self.torch.load(folder / OPTIMIZER_FILE, weights_only=True))

    def save_add_on(self, folder: Path) -> None:
        self.model.save_pretrained(str(folder), safe_serialization=True)
