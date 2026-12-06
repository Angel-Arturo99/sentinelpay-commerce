FROM python:3.12.10-slim
WORKDIR /project
COPY integrations/woocommerce/dev/full-stack-requirements.txt /tmp/dev-requirements.txt
RUN pip install --no-cache-dir -r /tmp/dev-requirements.txt
COPY core ./core
COPY dashboard ./dashboard
COPY integrations/woocommerce/dev/whole_stack.py ./integrations/woocommerce/dev/whole_stack.py
CMD ["python","integrations/woocommerce/dev/whole_stack.py","--compose"]
