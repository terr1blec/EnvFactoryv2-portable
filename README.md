### Quick Start

Clone the repo together with the `verl` submodule:
```
git clone --recurse-submodules https://github.com/RolandXMR/ToolAgent.git
cd ToolAgent
```
If you already cloned without `--recurse-submodules`, fetch the submodule with:
```
git submodule update --init --recursive
```

Set up the environment:
```
conda create -n toolagent python=3.12
conda activate toolagent

pip install -r requirements.txt
```

Run EnvGen with `python run_envgen.py`
Run QueryGen with `python run_querygen.py`
Visualize your log via `python src/app/app.py`


### Question
EnvGen:
1. Code Agent, Test Agent重复的有点多，能不优化（比如Code只Code不Test）
2. Draft Agent生成的rubrics如何提高质量，目前有点trivial和细枝末节，一个更加higher level的constraints，rules

QueryGen:
1. Evolve loop合不合理

建议：
1. 先造两个环境，然后先看环境质量
2. 再跑QueryGen
3. 全用ds flash