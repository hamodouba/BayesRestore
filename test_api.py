import requests, time

with open('beard.jpeg', 'rb') as f:
    resp = requests.post(
        'http://127.0.0.1:5000/restore',
        files={'image': ('beard.jpeg', f, 'image/jpeg')},
        data={
            'sigma_n':     '0.2',
            'sigma_p':     '0.1',
            'iterations':  '40',
            'burn_in':     '8',
            'add_noise':   'true',
            'noise_level': '0.15'
        }
    )

print('POST status:', resp.status_code)
data = resp.json()
print('Response:', data)

if 'job_id' in data:
    job_id = data['job_id']
    print('Job ID:', job_id)
    for i in range(90):
        time.sleep(1)
        r2 = requests.get('http://127.0.0.1:5000/status/' + job_id)
        s  = r2.json()
        prog = s.get('progress', 0)
        print(f'[{i+1}s] status={s["status"]} progress={prog}%')
        if s['status'] == 'done':
            print('PSNR MMSE:', s.get('psnr_mmse', '?'), 'dB')
            print('PSNR MAP:', s.get('psnr_map', '?'), 'dB')
            print('SUCCESS – noisy len:', len(s.get('noisy_b64', '')),
                  '| MMSE len:', len(s.get('mmse_b64', '')),
                  '| MAP len:', len(s.get('map_b64', '')))
            break
        elif s['status'] == 'error':
            print('ERROR:', s.get('error'))
            break
else:
    print('No job_id in response')
