"""Check deployment readiness and optionally execute trusted sandbox smoke cases."""
import argparse
import os
import tempfile

from app.services import coding_judge, coding_test_adapters


def main(argv=None):
    """Return nonzero when readiness or any requested isolated execution fails."""
    parser = argparse.ArgumentParser(description='检查本地测试用例运行环境，不访问业务数据库')
    parser.add_argument('--run', action='store_true', help='在 Docker 内实际运行 C++11、C++20、C、Python 和力扣函数测试')
    args = parser.parse_args(argv)
    ready = coding_judge.availability()
    print(f"[{ready['reason']}] {ready['notice']}")
    if not ready['available']:
        return 1
    if not args.run:
        print('镜像检查通过；使用 --run 验证实际编译、挂载和执行。')
        return 0
    print(f'执行账号 UID={os.getuid()}，临时目录={tempfile.gettempdir()}')
    cases = [{'input': '2 3\n', 'output': '5'}]
    programs = {
        'cpp11': '#include <iostream>\nint main(){int a,b;std::cin>>a>>b;std::cout<<a+b;}',
        'cpp20': '#include <algorithm>\n#include <iostream>\n#include <vector>\nint main(){std::vector<int> a{3,1,2};std::ranges::sort(a);for(int x:a)std::cout<<x;}',
        'c': '#include <stdio.h>\nint main(){int a,b;scanf("%d%d",&a,&b);printf("%d",a+b);return 0;}',
        'python3': 'print(sum(map(int,input().split())))',
    }
    failed = False
    for language, source in programs.items():
        try:
            result = coding_judge.evaluate(language, source,
                [{'input': '', 'output': '123'}] if language == 'cpp20' else cases)
        except (coding_judge.JudgeUnavailable, ValueError, OSError) as error:
            print(f'{language}: {error}')
            failed = True
            continue
        print(f"{language}: {result['status']}\n{result['detail']}")
        failed |= result['status'] != 'Accepted'
    meta = {'name': 'findTargetSumWays', 'params': [
        {'name': 'nums', 'type': 'integer[]'}, {'name': 'target', 'type': 'integer'}],
        'return': {'type': 'integer'}}
    source = '''class Solution { public:
        int dfs(vector<int>& a,int i,int sum,int t){
            if(i==(int)a.size())return sum==t;
            return dfs(a,i+1,sum+a[i],t)+dfs(a,i+1,sum-a[i],t);
        }
        int findTargetSumWays(vector<int>& nums,int target){return dfs(nums,0,0,target);}
    };'''
    try:
        result = coding_test_adapters.evaluate('leetcode', 'cpp11', source,
            [{'input': 'nums=[1,1,1,1,1], target=3', 'output': '5'}], meta)
        print(f"LeetCode 494: {result['status']}\n{result['detail']}")
        failed |= result['status'] != 'Accepted'
    except (coding_judge.JudgeUnavailable, ValueError, OSError) as error:
        print(f'LeetCode 494: {error}')
        failed = True
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
