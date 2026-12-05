"""Independent editor entry point; does not instantiate the resident Controller."""
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Yohaku コンテンツエディタ')
    parser.add_argument('--content-root')
    parser.add_argument('--dialogue', action='store_true', help='会話エディタを開く')
    args=parser.parse_args()
    from companion.content_editor import run
    raise SystemExit(run(args.content_root, dialogue=args.dialogue))
