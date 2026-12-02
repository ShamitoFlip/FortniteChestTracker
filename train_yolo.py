"""Fine tuning opcional YOLO11n: nunca entrena automáticamente con datos insuficientes."""
import argparse
import json
from pathlib import Path

from yolo_dataset import ROOT,audit,export
from yolo_runtime import runtime,check_classes,object_metrics,publish_checkpoint
from indicator_tools import save_json


def train(dataset,pretrained='yolo11n.pt',epochs=60,imgsz=640,batch=4,device='auto',
          project=ROOT/'runs'/'yolo',name='fortnite',resume=None):
    if not 1<=epochs<=1000 or not 320<=imgsz<=1920 or imgsz%32 or not 1<=batch<=64:
        raise ValueError('Épocas 1–1000, imgsz 320–1920 múltiplo de 32, batch 1–64')
    audit_report=audit(dataset)
    if not audit_report['ready']:
        raise ValueError('Entrenamiento BLOQUEADO antes de cargar PyTorch:\n'+'\n'.join(audit_report['reasons']))
    data=export(dataset)
    if resume:
        resume=Path(resume).resolve()
        if not resume.is_file():
            raise ValueError('No existe el checkpoint para reanudar')
        run_dir=resume.parent.parent
        manifest=json.loads((run_dir/'tracker_run.json').read_text(encoding='utf-8-sig'))
        if manifest['dataset_fingerprint']!=audit_report['fingerprint']:
            raise ValueError('Cambió el dataset desde el entrenamiento: iniciar otra ejecución para conservar reproducibilidad')
    else:
        run_dir=Path(project).resolve()/name
        if run_dir.exists():
            raise ValueError('La ejecución ya existe; usa --resume o un --name distinto')
        manifest={'dataset_fingerprint':audit_report['fingerprint'],'dataset':str(Path(dataset).resolve()),
            'train_sessions':audit_report['sessions']['train'],'val_sessions':audit_report['sessions']['val'],
            'source_hashes':audit_report['source_hashes'],
            'pretrained':str(pretrained),'imgsz':imgsz,'batch':batch,'epochs':epochs}
    torch,YOLO,selected=runtime(device)
    print(f'Dispositivo: {torch.cuda.get_device_name(0) if selected!="cpu" else "CPU"} | CUDA={torch.cuda.is_available()}')
    model=YOLO(str(resume or pretrained),task='detect')
    if resume:
        check_classes(model.names)
    run_dir.mkdir(parents=True,exist_ok=True)
    save_json(run_dir/'tracker_run.json',manifest)

    def saved(trainer):
        for path in (trainer.last,trainer.best):
            publish_checkpoint(path,manifest,trainer.epoch+1)

    model.add_callback('on_model_save',saved)
    if resume:
        model.train(resume=True,device=selected,workers=0)
    else:
        model.train(data=str(data),epochs=epochs,imgsz=imgsz,batch=batch,device=selected,
            project=str(run_dir.parent),name=run_dir.name,exist_ok=True,workers=0,
            pretrained=True,save=True,save_period=5,patience=20,seed=42,cache=False,
            fliplr=0.,flipud=0.,degrees=0.,mosaic=0.,mixup=0.)
    # HUD y letras no se voltean; tampoco se sintetizan escenas mezcladas como si fueran partidas reales.
    best=Path(model.trainer.best)
    check_classes(model.names)
    evaluated=YOLO(str(best)).val(data=str(data),split='val',device=selected,workers=0,imgsz=imgsz)
    report=object_metrics(evaluated)
    save_json(run_dir/'tracker_metrics.json',report)
    for checkpoint in (best,Path(model.trainer.last)):
        sidecar=checkpoint.with_suffix('.tracker.json')
        saved_epoch=json.loads(sidecar.read_text(encoding='utf-8-sig'))['trained_epochs'] if sidecar.exists() else model.trainer.epoch+1
        publish_checkpoint(checkpoint,manifest,saved_epoch)
    print(json.dumps(report,indent=2,ensure_ascii=False))
    return best


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,default=ROOT/'dataset')
    parser.add_argument('--audit',action='store_true')
    parser.add_argument('--pretrained',default='yolo11n.pt')
    parser.add_argument('--epochs',type=int,default=60)
    parser.add_argument('--imgsz',type=int,default=640)
    parser.add_argument('--batch',type=int,default=4)
    parser.add_argument('--device',choices=('auto','cpu','cuda'),default='auto')
    parser.add_argument('--project',type=Path,default=ROOT/'runs'/'yolo')
    parser.add_argument('--name',default='fortnite')
    parser.add_argument('--resume',type=Path)
    args=parser.parse_args()
    try:
        if args.audit:
            print(json.dumps(audit(args.dataset),indent=2,ensure_ascii=False))
        else:
            print('Pesos:',train(args.dataset,args.pretrained,args.epochs,args.imgsz,args.batch,args.device,
                                args.project,args.name,args.resume))
        return 0
    except KeyboardInterrupt:
        print('Entrenamiento interrumpido; reanuda desde el último last.pt disponible.')
        return 0
    except (OSError,ValueError,RuntimeError,KeyError) as exc:
        print(f'Error entrenamiento YOLO: {exc}')
        return 1


if __name__=='__main__':
    raise SystemExit(main())
