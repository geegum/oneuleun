"""Download the two public inference models into the ignored models directory."""
import argparse
from pathlib import Path

from huggingface_hub import snapshot_download

ROOT = Path(__file__).resolve().parent.parent
MODELS = {
    'qwen': ('unsloth/Qwen3-14B-unsloth-bnb-4bit', '46105e245750aad3be7fd1d81c21cb03a0e438ed', 'qwen3-14b-nf4',
             ['*.json', '*.jinja', '*.txt', '*.safetensors']),
    'e5': ('intfloat/multilingual-e5-small', '614241f622f53c4eeff9890bdc4f31cfecc418b3', 'multilingual-e5-small',
           ['config.json', 'model.safetensors', 'sentencepiece.bpe.model',
            'special_tokens_map.json', 'tokenizer.json', 'tokenizer_config.json']),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only', choices=MODELS, help='Download only one model.')
    args = parser.parse_args()
    for name, (repo, revision, folder, patterns) in MODELS.items():
        if args.only and args.only != name:
            continue
        destination = ROOT / 'models' / folder
        print(f'Downloading {repo} to {destination}', flush=True)
        snapshot_download(repo_id=repo, revision=revision, local_dir=str(destination), allow_patterns=patterns)


if __name__ == '__main__':
    main()
