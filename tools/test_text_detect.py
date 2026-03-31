import os
import cv2
import numpy as np
from paddleocr import TextDetection

# Initialize model
model = TextDetection(
    model_name="PP-OCRv5_server_det",
    model_dir="/home/hanchuanyi/workspace/IQC/pipeline_IQC/models/text_dec_model/iqc_text_detect"
)

# Input and output paths
input_img = "data/test_images/test_text_detection_full_image/Image_20251230104006323.jpg"
output_dir = "output"
os.makedirs(output_dir, exist_ok=True)

# Run detection
output = model.predict(input=input_img, batch_size=1)

# Print results
print(f"\n{'='*60}")
print(f"Detection Results for: {os.path.basename(input_img)}")
print(f"{'='*60}")

if output and len(output) > 0:
    result = output[0]
    
    # Check actual output type
    print(f"Output type: {type(result)}")
    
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
