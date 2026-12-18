import json
from eval_java_mut import evaluate_tasks
with open("results/lloc50_cross_language/deepseek_flash_src/java/undertow.json", "r") as f:
    data = json.load(f)

for item in data:
    item1 = [item]
    name = item["name"]
    data_file = "test_results/undertow_pit_91kk9ruj/task.json"
    output_dir = f"test_results/DS_undertow_pit_91kk9ruj/{name}"
    with open(data_file, "w") as f:
        json.dump(item1, f, indent=4)
    evaluate_tasks(None, None, data_file, output_dir, "adverbug-undertow-check:latest")
    
