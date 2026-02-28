
from paddleocr import TextRecognition
model = TextRecognition(model_name="PP-OCRv5_mobile_rec",model_dir="/home/hanchuanyi/workspace/IQC/pipeline_IQC/models/text_rec_model/mobile",)
output = model.predict(input="data/test_images/test_recognition/field_1_roi.jpg", batch_size=1)
for res in output:
    res.print()
    res.save_to_img(save_path="./output/")
    res.save_to_json(save_path="./output/res.json")





