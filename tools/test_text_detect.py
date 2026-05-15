import os
import argparse
import cv2
import numpy as np
from paddleocr import TextDetection

parser = argparse.ArgumentParser(description="Test PaddleOCR text detection")
parser.add_argument(
    "--input",
    default="/home/hanchuanyi/workspace/IQC/pipeline_IQC/data/test_15_images/音频扫频信号发生器.png",
    help="Input image path",
)
parser.add_argument(
    "--output",
    default="output",
    help="Output directory for visualization",
)
parser.add_argument(
    "--model-dir",
    default="/home/hanchuanyi/workspace/IQC/pipeline_IQC/models/text_dec_model/iqc_text_detect",
    help="PaddleOCR detection model directory",
)
parser.add_argument(
    "--device",
    default="gpu:0",
    help="Device to run inference on, e.g. gpu:0 or cpu",
)
args = parser.parse_args()


def create_model(device: str, *, enable_mkldnn: bool = True, enable_cinn: bool = True):
    return TextDetection(
        model_name="PP-OCRv5_server_det",
        model_dir=args.model_dir,
        device=device,
        enable_mkldnn=enable_mkldnn,
        enable_cinn=enable_cinn,
    )


# Input and output paths
input_img = args.input
output_dir = args.output
os.makedirs(output_dir, exist_ok=True)

# Initialize model and run detection:
# 1) requested device
# 2) if CUDA OOM -> CPU
# 3) if CPU oneDNN/PIR unsupported -> CPU with mkldnn/cinn disabled
try:
    model = create_model(args.device)
    output = model.predict(input=input_img, batch_size=1)
except OSError as e:
    err_msg = str(e).lower()
    if "out of memory" in err_msg and args.device.lower() != "cpu":
        print("CUDA OOM detected, fallback to CPU...")
        try:
            model = create_model("cpu")
            output = model.predict(input=input_img, batch_size=1)
        except NotImplementedError as e2:
            e2_msg = str(e2)
            if "ConvertPirAttribute2RuntimeAttribute" in e2_msg:
                print("CPU oneDNN path unsupported, retry with enable_mkldnn=False and enable_cinn=False...")
                model = create_model("cpu", enable_mkldnn=False, enable_cinn=False)
                output = model.predict(input=input_img, batch_size=1)
            else:
                raise
    else:
        raise
except NotImplementedError as e:
    err_msg = str(e)
    if args.device.lower() == "cpu" and "ConvertPirAttribute2RuntimeAttribute" in err_msg:
        print("CPU oneDNN path unsupported, retry with enable_mkldnn=False and enable_cinn=False...")
        model = create_model("cpu", enable_mkldnn=False, enable_cinn=False)
        output = model.predict(input=input_img, batch_size=1)
    else:
        raise

# Print results
print(f"\n{'='*60}")
print(f"Detection Results for: {os.path.basename(input_img)}")
print(f"{'='*60}")

if output and len(output) > 0:
    result = output[0]
    
    # Check actual output type
    print(f"Output type: {type(result)}")
    print(f"Output content: {result}")
    # Handle different output formats
    if isinstance(result, dict):
        # If result is a dictionary with 'dt_polys' key
        boxes = result.get('dt_polys', [])
    elif isinstance(result, (list, tuple)):
        boxes = result
    else:
        print(f"\n✗ Unexpected output format: {type(result)}")
        boxes = []
    
    # Check if boxes is not empty (handle numpy arrays)
    has_boxes = False
    if isinstance(boxes, np.ndarray):
        has_boxes = boxes.size > 0
    elif boxes:
        has_boxes = len(boxes) > 0
    
    if has_boxes:
        print(f"\nNumber of detected text regions: {len(boxes)}")
        
        for i, box in enumerate(boxes):
            print(f"\nBox {i+1}:")
            if hasattr(box, 'tolist'):
                print(f"  Coordinates: {box.tolist()}")
            else:
                print(f"  Coordinates: {box}")
            
        # Load image for visualization
        img = cv2.imread(input_img)
        if img is not None:
            # Draw bounding boxes
            for i, box in enumerate(boxes):
                # Convert to numpy array if needed
                if not isinstance(box, np.ndarray):
                    box = np.array(box)
                
                # box should be shape (4, 2)
                pts = box.astype(np.int32).reshape((-1, 1, 2))
                cv2.polylines(img, [pts], isClosed=True, color=(0, 255, 0), thickness=3)
                
                # Add box number
                center_x = int(box[:, 0].mean())
                center_y = int(box[:, 1].mean())
                cv2.putText(img, str(i+1), (center_x, center_y), 
                           cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)
            
            # Save result
            output_path = os.path.join(output_dir, f"det_{os.path.basename(input_img)}")
            cv2.imwrite(output_path, img)
            print(f"\n✓ Visualization saved to: {output_path}")
        else:
            print(f"\n✗ Failed to load image: {input_img}")
    else:
        print("\n✗ No text regions detected!")
        print(f"   dt_polys shape: {boxes.shape if isinstance(boxes, np.ndarray) else 'N/A'}")
else:
    print("\n✗ No detection output!")
