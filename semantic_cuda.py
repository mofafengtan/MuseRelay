def main():
    import torch, json, time
    from transformers import BertModel
    from tokenizers import Tokenizer
    import numpy as np
    tok=Tokenizer.from_file("tokenizer.json")
    tok.enable_truncation(max_length=512)
    tok.enable_padding()
    model=BertModel.from_pretrained(".",local_files_only=True).eval().to("cuda:0")
    print(torch.cuda.get_device_name(),next(model.parameters()).device,flush=True)
    texts=json.load(open("texts.json"))
    order=sorted(range(len(texts)),key=lambda i:len(texts[i]))
    vectors=np.zeros((len(texts),512),dtype="<f4")
    start=time.time()
    with torch.inference_mode():
        for i in range(0,len(order),48):
            ids=order[i:i+48]
            batch=tok.encode_batch([texts[j] for j in ids])
            x=torch.tensor([b.ids for b in batch],device="cuda")
            mask=torch.tensor([b.attention_mask for b in batch],device="cuda")
            h=model(x,attention_mask=mask).last_hidden_state[:,0]
            assert h.is_cuda
            vectors[ids]=torch.nn.functional.normalize(h).cpu().numpy()
    assert np.isfinite(vectors).all()
    np.save("vectors.npy",vectors)
    print(vectors.shape,time.time()-start,torch.cuda.max_memory_allocated())

if __name__=='__main__':
    main()
