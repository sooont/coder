import pytest

from coder.intent import file_hint, navigate, source_question
from coder.remote import Site

A = Site("二号机", "demo", ("node2",), choose=True)
B = Site("九号机", "research", root="lab/demo", project="Model")
SITES = [A, B]


@pytest.mark.parametrize(
    "message",
    [
        "打开二号机我们来改一个代码",
        "去 ２ 号 机 上看看",
        "帮我切到二号外网",
        "顺手把2号机调出来，剩下我自己写",
        "先看 main.py，去二号机上找",
        "please open node2",
        "我想在二号机看看这个工程",
    ],
)
def test_direct_request(message):
    hint = navigate(message, SITES)
    assert hint.direct and hint.choices == (A,)


@pytest.mark.parametrize(
    "message",
    [
        "不要打开二号机",
        "打开十二号机",
        "打开 12 号机",
        "打开20号机",
        "明天打开二号机",
        "二号机和九号机有什么区别",
        "告诉我如何连接二号机",
        "你知道二号机的代码在哪吗",
        "Do not open node2",
        "I used to connect to node2",
        "README 里有打开二号机这一句",
        "为什么上次打开二号机",
        "如果我要切换到二号机",
        "“打开二号机”只是个例子",
        "切到二号机会断开吗",
        "这次就 2 号吧，项目我来选",
        "能否切换到九号机",
        "我想讨论 src/二号机.py",
        "打开 /test/node2.py",
        "打开二号机\n看看",
    ],
)
def test_no_unintended_open(message):
    nav = navigate(message, SITES)
    assert nav is None or not nav.direct


def test_tail_and_source():
    assert navigate("打开二号机我们来改一个代码", SITES).remainder == "我们来改一个代码"
    nav = navigate("打开九号机的 Model 目录", SITES)
    assert nav.direct and nav.remainder == ""
    assert navigate("一起改代码吧，在二号机上", SITES).choices == (A,)
    assert source_question("我们就来维护coder的代码吧") == "project"
    assert source_question("coder的代码存在哪里") == "location"
    assert not source_question("Coder，帮我解释这段代码")
    assert not source_question("看看 src/coder.py 的源码")


@pytest.mark.parametrize(
    "message,path,a,b",
    [
        ("帮我看 src/我的工具.py 第 9 行", "src/我的工具.py", 9, 9),
        ("看看 src/cache.py的命中率", "src/cache.py", 0, 0),
        ("看 文件夹/我的工具.py:9", "文件夹/我的工具.py", 9, 9),
        ("看 src/我的配置.yaml:12的默认值", "src/我的配置.yaml", 12, 12),
        ("帮我看看 src/lib.v2/我的工具.py:9", "src/lib.v2/我的工具.py", 9, 9),
        ("请看 src/a.py#L9-L12的说明", "src/a.py", 9, 12),
        ("看 src/a.py:9:3 的说明", "src/a.py", 9, 9),
        ("给我看一下 main.py第5行", "main.py", 5, 5),
        ('打开 "dir with spaces/main.cpp":8', "dir with spaces/main.cpp", 8, 8),
        ("帮我看 README的标题", "README", 0, 0),
        ("请看 src/Makefile里的依赖", "src/Makefile", 0, 0),
        ("看看 src/配置文件里的依赖", "src/配置文件", 0, 0),
        ("请看 src/README的标题", "src/README", 0, 0),
        ("打开 ./main.py", "./main.py", 0, 0),
        ("帮我研究foo.py第3至8行", "foo.py", 3, 8),
    ],
)
def test_file_phrases(message, path, a, b):
    target = file_hint(message)
    assert (target.path, target.first, target.last) == (path, a, b)
