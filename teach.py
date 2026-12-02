"""Revisar ejemplos de enseñanza, auditar datos y preparar entrenamiento posterior."""
import argparse
import json
from pathlib import Path
from live_teaching import TeachingStore
from yolo_dataset import ROOT,audit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,default=ROOT/'dataset')
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('review');sub.add_parser('status');sub.add_parser('audit')
    undo=sub.add_parser('undo');undo.add_argument('--session-id')
    train=sub.add_parser('train');train.add_argument('--device',choices=('auto','cpu','cuda'),default='auto')
    train.add_argument('--epochs',type=int,default=60);train.add_argument('--imgsz',type=int,default=640)
    train.add_argument('--batch',type=int,default=4);train.add_argument('--name',required=True)
    args=parser.parse_args()
    try:
        if args.command=='review':
            from teach_review import review_pending
            review_pending(args.dataset)
        elif args.command=='status':print(json.dumps(TeachingStore(args.dataset).pending(),indent=2,ensure_ascii=False))
        elif args.command=='undo':print(TeachingStore(args.dataset).undo(args.session_id))
        elif args.command=='audit':
            report=audit(args.dataset)
            report['teaching_pending_images']=len(TeachingStore(args.dataset).pending()) if (args.dataset/'teaching/teaching.sqlite3').exists() else 0
            print(json.dumps(report,indent=2,ensure_ascii=False))
        else:
            # Acción explícita independiente de main.py; misma auditoría y ningún reemplazo de best.pt.
            from train_yolo import train as train_model
            print(train_model(args.dataset,epochs=args.epochs,imgsz=args.imgsz,batch=args.batch,
                              device=args.device,name=args.name))
        return 0
    except KeyboardInterrupt:return 0
    except (OSError,ValueError,RuntimeError,KeyError) as exc:
        print(f'Enseñanza: {exc}');return 1


if __name__=='__main__':raise SystemExit(main())
