"""Auditoría y entrenamiento supervisado; rechaza datos insuficientes/no revisados."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random

import numpy as np

from review import list_examples, load_example

ROOT = Path(__file__).resolve().parent
KINDS = {'negativos': 0, 'abiertos': 1, 'destruidos': 2}


def audit(root):
    all_examples, usable = [], []
    for path in list_examples(root):
        _, video, data = load_example(root, path)
        item = {'path': str(video), 'metadata': data}
        all_examples.append(item)
        if (data.get('reviewed') and data.get('training_approved') and data.get('complete')
                and not data.get('discarded') and data.get('session_id')):
            usable.append(item)
    return all_examples, usable


def train(root, output, device='auto', epochs=30):
    all_examples, usable = audit(root)
    counts = Counter(item['metadata']['label'] for item in usable)
    sessions = sorted({item['metadata']['session_id'] for item in usable})
    if any(counts[label] < 10 for label in KINDS) or len(sessions) < 3:
        raise ValueError('Entrenamiento rechazado: mínimo de arranque 10 clips revisados y aprobados '
                         'por clase y 3 sesiones independientes. Eso tampoco garantiza fiabilidad. '
                         f'Disponibles: {dict(counts)}, sesiones={len(sessions)}.')
    from temporal_model import CONFIG, CLASSES, load_window, make_network, torch_runtime
    torch, selected = torch_runtime(device)
    torch.manual_seed(42)
    random.Random(42).shuffle(sessions)
    # Separar por sesión impide que clips solapados aparezcan a ambos lados.
    validation_sessions = set(sessions[:max(1, len(sessions) // 4)])
    splits = [[], []]
    for item in usable:
        data = item['metadata']
        end = min(data['event_offset_seconds'] + 1, data['duration_seconds'] - 1 / data['fps'])
        if end < CONFIG['seconds']:
            raise ValueError('Clip sin suficiente contexto antes de la etiqueta')
        window = load_window(item['path'], end)
        splits[int(data['session_id'] in validation_sessions)].append((window, KINDS[data['label']]))
    if any({label for _, label in split} != {0, 1, 2} for split in splits):
        raise ValueError('Las tres clases deben existir en entrenamiento y validación por sesión. '
                         'Recopila más sesiones; no se usará una partición que mezcle clips solapados.')
    network = make_network(torch).to(selected)
    optimizer = torch.optim.Adam(network.parameters(), lr=.001)
    criterion = torch.nn.CrossEntropyLoss()
    dataset = torch.utils.data.TensorDataset(torch.from_numpy(np.stack([x for x, _ in splits[0]])),
                                             torch.tensor([y for _, y in splits[0]]))
    loader = torch.utils.data.DataLoader(dataset, batch_size=8, shuffle=True, num_workers=0)
    print(f'Entrenando en {selected}: train={len(splits[0])}, validación={len(splits[1])}')
    for epoch in range(epochs):
        network.train()
        total_loss = 0
        for inputs, labels in loader:
            inputs, labels = inputs.to(selected), labels.to(selected)
            optimizer.zero_grad()
            loss = criterion(network(inputs), labels)
            loss.backward()
            optimizer.step()
            total_loss += float(loss.detach().cpu())
        print(f'Época {epoch + 1}/{epochs}: loss={total_loss / len(loader):.4f}', flush=True)
    network.eval()
    confusion = np.zeros((3, 3), dtype=int)
    with torch.inference_mode():
        for window, label in splits[1]:
            predicted = int(network(torch.from_numpy(window).unsqueeze(0).to(selected)).argmax())
            confusion[label, predicted] += 1
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    torch.save({'architecture': 'chest-cnn-gru-v1', 'config': CONFIG, 'classes': list(CLASSES),
                'state_dict': network.cpu().state_dict(), 'trained_samples': len(splits[0]),
                'train_sessions': [s for s in sessions if s not in validation_sessions],
                'validation_sessions': sorted(validation_sessions), 'validation_confusion': confusion.tolist()}, output)
    print('Matriz validación (filas=real, columnas=predicción, negativo/abierto/destruido):', confusion.tolist())
    print(f'Pesos guardados: {output}. Falta evaluación en sesiones nuevas antes de confiar en el contador.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset')
    parser.add_argument('--audit', action='store_true')
    parser.add_argument('--output', type=Path, default=ROOT / 'models' / 'temporal.pt')
    parser.add_argument('--device', choices=('auto', 'cpu', 'cuda'), default='auto')
    parser.add_argument('--epochs', type=int, default=30)
    args = parser.parse_args()
    try:
        if args.audit:
            all_examples, usable = audit(args.dataset)
            print(json.dumps({'total_clips': len(all_examples),
                              'labels': dict(Counter(x['metadata']['label'] for x in all_examples)),
                              'approved_for_training': len(usable)}, indent=2))
            return 0
        if args.epochs < 1:
            parser.error('--epochs debe ser positivo')
        train(args.dataset, args.output, args.device, args.epochs)
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(f'Error: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
